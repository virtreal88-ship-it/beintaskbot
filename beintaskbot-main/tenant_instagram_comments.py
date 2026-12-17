"""Rights for public Instagram comments, checked separately from Direct message ownership."""
import hashlib
import json
import re
from http.client import HTTPException
from uuid import UUID
from aiohttp import ClientError,web
from psycopg import OperationalError

from tenant_ai_agents_api import _expected,_origin
from tenant_browser_calls_api import HEADERS,body
from tenant_instagram_api import target
from tenant_instagram_inbox import _fetch,_forward,dispatch_io
from tenant_instagram_source import allowed,source_for
from tenant_instagram_work import _visible,principal,require_route,route_key,source_revision
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect
from worker_crm_capacity import CapacityUnavailable,WorkPool,session_io


TEXT={'private_reply','public_reply'}
ACTIONS=TEXT|{'hide','unhide','delete'}
comments_io=WorkPool('crm-instagram-comments',3,6,6,1800)


def validate(command):
    if isinstance(command,dict) and command.get('action')=='reconcile':
        if (set(command)!={'action','target_action','request','generation','id'} or command['target_action'] not in ACTIONS
                or not re.fullmatch('[1-9][0-9]{0,31}',str(command['id'])) or not re.fullmatch('[a-f0-9]{32}',str(command['generation']))):
            raise ValueError('invalid_reconciliation')
        command['request']=str(UUID(command['request']));return command
    if isinstance(command,dict) and command.get('action')=='mark_read':
        if (set(command)=={'action','through','generation'} and type(command['through']) is int
                and 0<command['through']<2**63 and re.fullmatch('[0-9a-f]{32}',str(command['generation']))):return command
        raise ValueError('invalid_read')
    if not isinstance(command,dict) or command.get('action') not in ACTIONS:raise ValueError('invalid_action')
    if set(command)!={'request','generation','id','action'}|({'text'} if command['action'] in TEXT else set()):
        raise ValueError('invalid_fields')
    if (not isinstance(command['id'],str) or not re.fullmatch(r'[1-9][0-9]{0,31}',command['id'])
            or not isinstance(command['generation'],str) or not re.fullmatch('[0-9a-f]{32}',command['generation'])):
        raise ValueError('invalid_target')
    command['request']=str(UUID(command['request']))
    if command['action'] in TEXT:
        text=command['text']
        if not isinstance(text,str) or not text.strip() or len(text.encode())>1000:raise ValueError('invalid_message')
    return command


def project(profile,page):
    if (page.get('provider')!='instagram' or not re.fullmatch('[0-9a-f]{32}',str(page.get('generation') or ''))
            or not isinstance(page.get('items'),list) or len(page['items'])>25):
        raise TenantLinearError('invalid_provider_page',503)
    generation=page['generation']
    with _connect() as conn,conn.cursor() as cur:
        tenant,actor,current=principal(cur,profile)
        source=source_for(tenant)
        # One authorized lifecycle snapshot per comments page, not one query and
        # advisory lock per linked thread. Mutations still use require_route's
        # exact route lock to recheck the current assignee before dispatch.
        keys={}
        for item in page['items']:
            if not item.get('peer') or not item.get('thread'):continue
            try: keys[(item['thread'],item['peer'])]=route_key(current,item['thread'],item['peer'],generation)[2:]
            except TenantLinearError as error:
                if error.status not in (403,404,409):raise
        work_by_route={}
        if keys:
            routes=sorted(set(keys.values()))
            cur.execute('''SELECT w.thread,w.source_revision,w.state,w.operator_id
                FROM saas_instagram_dialog_work w JOIN
                unnest(%s::text[],%s::text[]) AS wanted(thread,revision)
                ON w.thread=wanted.thread AND w.source_revision=wanted.revision
                WHERE w.tenant_id=%s::uuid AND w.source_id=%s::uuid''',
                ([key[0] for key in routes],[key[1] for key in routes],tenant,source))
            work_by_route={(row['thread'],row['source_revision']):row for row in cur.fetchall()}
        rows=[]
        for item in page['items']:
            row={k:item.get(k) for k in ('id','media','parent','username','body','created','hidden','kind','permalink','caption','private_used','pending_checks')}
            peer=item.get('peer');thread=item.get('thread')
            can_private=item.get('thread_count')==0
            if peer and thread:
                key=keys.get((thread,peer))
                work=work_by_route.get(key,{})
                if key and _visible(current,work):
                    row['route']={'provider':'instagram','conversation_id':thread,'channel_id':source,'lead_id':0,
                                  'source_revision':key[1]}
                    can_private=work.get('state')=='accepted' and str(work.get('operator_id'))==str(actor)
            row['private_available']=bool(can_private and peer and peer!=page.get('account_id')
                and row['kind'] in ('REELS','FEED','STORY','LIVE','AD') and not row['private_used'])
            rows.append(row)
        return {'items':rows,'next':page.get('next'),'next_reply':page.get('next_reply'),'generation':generation,'sync_status':page.get('sync_status'),
                'summary':page.get('summary'),
                'can_reply':allowed(current,'update'),'can_delete':allowed(current,'delete')}


def dispatch(profile,data,proof=None,*,connect=None,native_guard=None):
    with (connect or _connect)() as conn,conn.cursor() as cur:
        if native_guard is not None:
            native_guard(cur)
        action=data.get('target_action',data['action'])
        right={'delete':'delete','mark_read':'view'}.get(action,'update')
        _,actor,current=principal(cur,profile,right)
        if action=='private_reply':
            if (not isinstance(proof,dict) or proof.get('id')!=data['id'] or proof.get('generation')!=data['generation']
                    or not re.fullmatch('[1-9][0-9]{0,31}',str(proof.get('peer') or '')) or 'thread' not in proof):
                raise TenantLinearError('comment_route_changed',409)
            if proof['thread'] is not None:
                work=require_route(cur,current,proof['thread'],proof['peer'],proof['generation'],update=True)
                if work.get('state')!='accepted' or str(work.get('operator_id'))!=str(actor):
                    raise TenantLinearError('accept_existing_dialog',409)
            data={**data,'proof':proof}
        url,headers=target(current,'comments')
        # Hold the same grant and member locks as source revocation while handing the request to the gateway.
        return _forward(url,headers,data)


def handler(member,origin):
    async def handle(request):
        try:
            profile=await session_io.run(member,request)
            if not allowed(profile):raise TenantLinearError('source_unavailable',404)
            _expected(request.query,profile)
            query=set(request.query)-{'expected_user_id','expected_tenant_id'}
            if request.method=='GET':
                params={k:request.query[k] for k in query}
                if not (query<={'before'} or 'parent' in query and query<={'parent','after'}):raise ValueError('invalid_query')
                for key in ('before','parent'):
                    if key in params and not re.fullmatch('[1-9][0-9]{0,31}',params[key]):raise ValueError('invalid_cursor')
                if 'after' in params and not 1<=len(params['after'])<=4096:raise ValueError('invalid_cursor')
                url,headers=target(profile,'comments')
                page=await _fetch(url,headers,params)
                data=await comments_io.run(project,profile,page)
                payload=json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()
                tag='"'+hashlib.sha256(payload).hexdigest()+'"'
                headers={**HEADERS,'ETag':tag}
                if request.headers.get('If-None-Match')==tag:
                    return web.Response(status=304,headers=headers)
                return web.Response(body=payload,content_type='application/json',headers=headers)
            else:
                _origin(request,origin)
                if query or request.content_type!='application/json':raise ValueError('invalid_request')
                cmd=validate(json.loads(await body(request,4096)))
                proof=None
                if cmd.get('target_action',cmd['action'])=='private_reply':
                    if not allowed(profile,'update'):raise TenantLinearError('source_unavailable',404)
                    url,headers=target(profile,'comments')
                    proof=await _fetch(url,headers,{'known':cmd['id']})
                data=await dispatch_io.run(dispatch,profile,cmd,proof)
            return web.json_response(data,headers=HEADERS)
        except TenantLinearError as error:return web.json_response({'error':str(error)},status=error.status,headers=HEADERS)
        except (KeyError,ValueError,TypeError):return web.json_response({'error':'invalid_request'},status=400,headers=HEADERS)
        except (ClientError,TimeoutError,OSError,HTTPException,OperationalError,CapacityUnavailable):
            return web.json_response({'error':'comments_unavailable'},status=503,headers=HEADERS)
    return handle
