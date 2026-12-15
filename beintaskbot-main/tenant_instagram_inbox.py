"""Operator API for the pinned Direct account and its permission-filtered CRM history."""
import hashlib
import json
import logging
import re
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlsplit
from uuid import UUID

from aiohttp import ClientError, ClientSession, ClientTimeout, web
from psycopg import OperationalError
from psycopg.errors import UndefinedTable
from tenant_ai_agents_api import _expected, _origin
from tenant_browser_calls_api import HEADERS, body
from tenant_instagram_api import target
from tenant_instagram_source import allowed
from tenant_instagram_work import operate, project_list, required_action
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import CapacityUnavailable, WorkPool, dialog_io, session_io

# A bounded pool holds a route lock through one provider dispatch, independently
# of request cancellation. Login and other channels retain their own capacity.
dispatch_io = WorkPool('crm-instagram-dispatch',3,6,50,9000)
capability_io = WorkPool('crm-instagram-ai-options',2,2,2,1000)
COMMON = {'expected_tenant_id','expected_user_id','source_revision'}


def _ai_capabilities(profile,page):
    # The history already passed the mandatory route checks. Optional services
    # may be off, still migrating, or temporarily unavailable independently.
    result={'can_transcribe':False}
    if page.get('can_reply'):
        try:
            from tenant_instagram_ai import options
            result['ai']=options(profile,page)
        except Exception as error:
            logging.getLogger(__name__).warning('instagram_draft_options_unavailable type=%s',type(error).__name__)
            result['ai']={'available':False,'reason':'ai_company_not_ready'}
    if page.get('can_comment'):
        try:
            from tenant_instagram_transcription import can_transcribe
            result['can_transcribe']=can_transcribe(profile,page)
        except Exception as error:
            logging.getLogger(__name__).warning('instagram_audio_options_unavailable type=%s',type(error).__name__)
    return result


def _mode(request):
    if len(request.query)!=len(set(request.query)): raise TenantLinearError('invalid_request',400)
    query=set(request.query)-COMMON
    if request.method=='GET':
        if query=={'notice'}: return 'notice'
        if query=={'journal','thread'} and request.query['journal']=='1': return 'journal'
        if query in ({'queue_revision'},{'queue_revision','known_revision'}) and request.query['queue_revision']=='1': return 'queue_revision'
        if query=={'transfer_targets','thread'} and request.query['transfer_targets']=='1': return 'targets'
        if 'thread' in query and query<={'thread','before','limit'}: return 'history'
        if query<={'limit','offset','company_age','company_age_proof'}: return 'list'
    if request.method=='POST':
        if query=={'ai'} and request.query['ai'] in ('reply','review','assign'): return request.query['ai']
        for name in ('work','read','comment'):
            if query=={name} and request.query[name]=='1': return name
        if not query: return 'send'
    raise TenantLinearError('invalid_request',400)


def _body(mode,data):
    fields={'send':{'thread','request','text','revision','source_revision'},
            'work':{'thread','request','action','revision','source_revision'},
            'comment':{'thread','request','note','revision','source_revision'},
            'read':{'thread','read_through','source_revision'},
            **{name:{'thread','request','source_message_id','revision','source_revision'} for name in ('reply','review','assign')}}[mode]
    if not isinstance(data,dict): raise ValueError
    if mode=='send' and 'reply_to' in data:
        fields.add('reply_to')
        if not isinstance(data['reply_to'],str) or not 1<=len(data['reply_to'])<=1024: raise ValueError
    if mode=='send' and 'template' in data:
        from tenant_instagram_templates import validate
        if 'reply_to' in data:raise ValueError
        validate(data.get('text'),data['template'])
        fields.add('template')
    if mode=='assign':
        fields.update(('agent_id','assignment_revision'))
        if type(data.get('assignment_revision')) is not int or not 0<=data['assignment_revision']<2**63: raise ValueError
        if data.get('agent_id') is not None:
            if not isinstance(data['agent_id'],str): raise ValueError
            data['agent_id']=str(UUID(data['agent_id']))
    if mode=='work':
        if data.get('action')=='transfer': fields.add('target')
        if data.get('action')=='dismiss': fields.add('message')
    if set(data)!=fields: raise ValueError
    if mode!='read':
        if type(data['revision']) is not int or not 0<=data['revision']<2**63: raise ValueError
        if not isinstance(data['request'],str): raise ValueError
        data['request']=str(UUID(data['request']))
    for name in fields-{'revision','template','assignment_revision','agent_id'}:
        if not isinstance(data[name],str) or not data[name] or '\x00' in data[name]: raise ValueError
    if mode=='work' and (data['action'] not in {'accept','start','close','transfer','dismiss','takeover','resume_ai'}
            or 'target' in data and not re.fullmatch('[1-9][0-9]{0,17}',data['target'])):
        raise ValueError
    if mode=='send' and (not data['text'].strip() or len(data['text'].encode())>1000): raise ValueError
    return data


async def _fetch(url,headers,params):
    async with ClientSession(timeout=ClientTimeout(total=8),trust_env=False) as client:
        async with client.get(url,params=params,headers=headers,allow_redirects=False) as remote:
            if remote.status!=200:
                raise TenantLinearError('source_unavailable',remote.status if remote.status in {400,403,404,409,429} else 503)
            return await remote.json()


def _forward(url,headers,data):
    address=urlsplit(url)
    connection=HTTPConnection(address.hostname,address.port,timeout=36)
    try:
        connection.request('POST',address.path,body=json.dumps(data).encode(),
                           headers={**headers,'Content-Type':'application/json'})
        res=connection.getresponse()
        if res.status!=200:
            raise TenantLinearError('source_unavailable',res.status if res.status in {400,403,404,409,429} else 503)
        return json.loads(res.read(16384))
    finally:
        connection.close()


async def handle(request,member,origin):
    try:
        profile=await session_io.run(member,request)
        mode=_mode(request)
        writing=request.method=='POST'
        if not allowed(profile,'view' if mode=='journal' else required_action(mode)):
            raise TenantLinearError('source_unavailable',404)
        _expected(request.query,profile)
        if mode=='queue_revision':
            from tenant_instagram_queue import read, updates, validate_known
            from tenant_instagram_source import source_for
            from worker_crm_capacity import dialog_revision_io
            known=validate_known(request.query.get('known_revision'))
            source=source_for(profile['tenant_id'])
            async def revision():
                current=await session_io.run(member,request)
                if not allowed(current):
                    raise TenantLinearError('source_unavailable',404)
                _expected(request.query,current)
                return await dialog_revision_io.run(read,current,source)
            result=await updates.read(profile,source,known,revision) if known else await revision()
            return web.json_response(result,headers=HEADERS)
        url,headers=target(profile,'dialogs')
        data={}
        if writing:
            _origin(request,origin)
            if request.content_type!='application/json': raise TenantLinearError('invalid_request',415)
            data=_body(mode,json.loads(await body(request,12288)))
            if not allowed(profile,required_action(mode,data)):
                raise TenantLinearError('source_unavailable',404)
        if mode=='notice':
            from tenant_instagram_notices import resolve
            from tenant_instagram_work import source_revision
            receipt=str(UUID(request.query['notice']))
            route=await dialog_io.run(resolve,profile,receipt)
            proof=await _fetch(url,headers,{'known':route['conversation_id'],'proof':'1'})
            if (proof.get('provider')!='instagram' or proof.get('thread')!=route['conversation_id']
                    or source_revision(route['channel_id'],proof.get('generation'),proof.get('peer'))!=route['source_revision']):
                raise TenantLinearError('notification_unavailable',404)
            result={'route':await dialog_io.run(resolve,profile,receipt)}
        elif mode=='list':
            limit=max(1,min(100,int(request.query.get('limit',50))))
            offset=max(0,int(request.query.get('offset',0)))
            company_age=request.query.get('company_age','all')
            age_proof=request.query.get('company_age_proof')
            if company_age not in {'all','new','old'} or age_proof not in {None,'1'}: raise ValueError
            page=await _fetch(url,headers,{'limit':str(limit),'offset':str(offset)})
            if page.get('provider')!='instagram': raise TenantLinearError('external_route_unproven',503)
            result=await dialog_io.run(project_list,profile,page,limit,offset,company_age,age_proof=='1')
        else:
            thread=data.get('thread') if writing else request.query['thread']
            revision=data.get('source_revision') if writing else request.query.get('source_revision')
            if not isinstance(thread,str) or not 1<=len(thread)<=512 or any(ord(ch)<33 for ch in thread):
                raise ValueError
            if not isinstance(revision,str) or not re.fullmatch(r'[0-9a-f]{64}',revision):
                raise TenantLinearError('external_route_changed',409)
            if mode=='journal':
                from tenant_instagram_ai_journal import authorize, read
                await dialog_io.run(authorize,profile)
                proof=await _fetch(url,headers,{'known':thread,'proof':'1'})
                current=await session_io.run(member,request)
                _expected(request.query,current)
                result=await dialog_io.run(read,current,thread,revision,proof)
                return web.json_response(result,headers={**HEADERS,'Cache-Control':'no-store'})
            if mode in ('reply','review','assign'):
                from tenant_instagram_ai import draft
                result=await draft(profile,request.query['ai'],data)
                return web.json_response(result,headers=HEADERS)
            if mode=='history':
                params={k:request.query[k] for k in ('thread','before','limit') if k in request.query}
                page=await _fetch(url,headers,params)
            else:
                proof=await _fetch(url,headers,{'known':thread,'proof':'1'})
                page={'dialog':{**proof,'id':proof.get('thread')}}
            if page.get('dialog',{}).get('provider')!='instagram' or page['dialog'].get('id')!=thread:
                raise TenantLinearError('external_route_unproven',409)
            pool=dispatch_io if mode in {'send','read'} else dialog_io
            result=await pool.run(operate,profile,mode,page,revision,data,lambda payload:_forward(url,headers,payload))
            if mode=='work' and result.get('state')=='applied':
                from tenant_instagram_queue import updates
                from tenant_instagram_source import source_for
                updates.publish(profile,source_for(profile['tenant_id']))
            if mode=='history':
                result['can_transcribe']=False
                from tenant_dialog_read_access import enabled_providers, scope_key
                if result.pop('read_scope_snapshot',False) is True and page['dialog'].get('peer') and 'instagram' in enabled_providers(profile):
                    route=dict(provider='instagram',channel_id=headers['X-Source-Id'],conversation_id=thread,lead_id=0)
                    result['independent_read_scope']=scope_key(profile['tenant_id'],route,revision)
            if mode=='history' and not request.query.get('before') and result.get('can_comment'):
                try:
                    result.update(await capability_io.run(_ai_capabilities,profile,result))
                except CapacityUnavailable:
                    result.update(ai={'available':False,'reason':'ai_company_not_ready'},can_transcribe=False)
        if writing:
            return web.json_response(result,headers=HEADERS)
        raw=json.dumps(result,ensure_ascii=False,separators=(',',':')).encode()
        tag='"'+hashlib.sha256(raw).hexdigest()+'"'
        if request.headers.get('If-None-Match')==tag:
            return web.Response(status=304,headers={**HEADERS,'ETag':tag})
        return web.Response(body=raw,content_type='application/json',headers={**HEADERS,'ETag':tag})
    except TenantLinearError as exc:
        return web.json_response({'error':str(exc)},status=exc.status,headers=HEADERS)
    except (OSError,HTTPException,ClientError,CapacityUnavailable,OperationalError,UndefinedTable,KeyError):
        return web.json_response({'error':'gateway_unavailable'},status=503,headers=HEADERS)
    except (TypeError,ValueError,UnicodeError):
        return web.json_response({'error':'invalid_request'},status=400,headers=HEADERS)
