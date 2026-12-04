"""One employee-initiated transcription per verified Direct audio attachment."""
import hashlib
import json
import re
from http.client import HTTPException
from uuid import UUID

from aiohttp import ClientError,web
from cryptography.fernet import InvalidToken
from psycopg import OperationalError

from tenant_ai_agents_api import _expected,_origin
from tenant_ai_asr_model import quote
from tenant_ai_spend_budget import reserve_media,settle_media
from tenant_browser_calls_api import HEADERS,body
from tenant_chat_ai_provider import transcribe
from tenant_connect_voice import FORMATS,VoiceError,transcription_model,validate_audio
from tenant_dialog_audio_transcription import _daily,_redact,digest
from tenant_external_dialog_route import attest
from tenant_instagram_api import target
from tenant_instagram_inbox import _fetch
from tenant_instagram_source import source_for
from tenant_instagram_work import principal,require_route
from tenant_linear_policy import TenantLinearError
from tenant_platform import _connect,_fernet
from tenant_tiktok_ai_draft import _context
from worker_crm_capacity import CapacityUnavailable,WorkPool,session_io

audio_io=WorkPool('crm-instagram-asr',2,3,165,9000)


def _route(profile,data,dialog):
    source=source_for(profile['tenant_id'])
    if not source:
        raise TenantLinearError('source_unavailable',404)
    route={'provider':'instagram','channel_id':source,'conversation_id':data['thread'],'lead_id':0}
    proof=attest(route,dialog)
    if proof['source_revision']!=data['source_revision']:
        raise TenantLinearError('external_route_changed',409)
    return proof


def _authority(cur,profile,proof,revision):
    tenant,actor,current=principal(cur,profile,'update')
    if source_for(tenant)!=proof['channel_id']:
        raise TenantLinearError('source_unavailable',404)
    work=require_route(cur,current,proof['conversation_id'],proof['peer_id'],proof['generation'],update=True)
    if work.get('state')!='accepted' or work.get('operator_id')!=actor or work.get('revision')!=revision:
        raise TenantLinearError('ai_dialog_assignment_required',409)
    _,_,_,agent=_context(cur,current,proof['channel_id'],provider='instagram',route=proof)
    from tenant_instagram_ai import binding
    assignment=binding(cur,tenant,proof)
    cur.execute("""SELECT status,metadata,updated_at,secrets FROM saas_tenant_integrations
                   WHERE tenant_id=%s AND provider='chat_ai' FOR SHARE""",(tenant,))
    integration=cur.fetchone() or {}
    config=integration.get('metadata') or {}
    if (integration.get('status') not in {'configured','connected'} or not integration.get('secrets')
            or any(config.get(k) is not True for k in ('enabled','consent','audio_enabled'))
            or config.get('copilot_enabled',True) is not True):
        raise TenantLinearError('audio_ai_disabled',409)
    model=transcription_model({'credential_source':'company','config':config})
    tariff=quote(model)
    version=digest([str(integration['updated_at']),agent['id'],agent['version'],assignment.get('revision',0),model,tariff])
    return {'tenant':tenant,'actor':actor,'provider':'instagram','config':config,'config_version':version,
            'model':model,'agent_id':agent['id'],'secrets':integration['secrets'],'view_channel':proof['channel_id'],
            'view_conversation':proof['conversation_id'],'view_lead':0}


def can_transcribe(profile,history):
    dialog=history.get('dialog') or {}
    work=history.get('work') or {}
    if not history.get('can_comment'):
        return False
    try:
        proof=_route(profile,{'thread':dialog.get('id'),'source_revision':work.get('source_revision')},
                     {**dialog,'thread':dialog.get('id')})
        with _connect() as conn,conn.cursor() as cur:
            _authority(cur,profile,proof,work['revision'])
        return True
    except (TenantLinearError,OperationalError):
        return False


def _content(profile,proof,data,*,verify):
    from tenant_instagram_attachments import _resource
    url,headers=target(profile,'dialogs')
    args={k:data[k] for k in ('thread','message','key')}
    params={**args,'peer':proof['peer_id'],'generation':proof['generation']}
    if verify:
        record=_resource(url.rsplit('/',1)[0]+'/attachment',headers,{**params,'verify':'1'})
        if record!={**args,'kind':'audio'}:
            raise TenantLinearError('audio_required',415)
        return
    mime,raw=_resource(url.rsplit('/',1)[0]+'/attachment',headers,params)
    mime={'audio/x-m4a':'audio/mp4'}.get(mime,mime)
    if mime not in FORMATS:
        raise TenantLinearError('audio_required',415)
    try:
        return validate_audio(raw,FORMATS[mime],mime)
    except VoiceError as error:
        raise TenantLinearError('audio_unavailable',415) from error


def _material(auth):
    try:
        secret=json.loads(_fernet().decrypt(bytes(auth['secrets'])))
        if (secret['provider']!='chat_ai' or secret['tenant_id']!=auth['tenant']
                or not isinstance(secret['api_key'],str) or not secret['api_key']):
            raise ValueError
        return secret['api_key']
    except (KeyError,ValueError,TypeError,InvalidToken):
        raise TenantLinearError('audio_ai_disabled',409) from None


def _receipt(cur,auth,request,source_hash):
    cur.execute("""SELECT input_hash,requested_by FROM saas_chat_ai_runs WHERE tenant_id=%s AND request_id=%s""",
                (auth['tenant'],request))
    prior=cur.fetchone()
    if prior and (prior['input_hash']!=source_hash or prior['requested_by']!=auth['actor']):
        raise TenantLinearError('request_id_conflict',409)
    cur.execute("""SELECT request_id::text,status,result FROM saas_chat_ai_runs WHERE tenant_id=%s AND provider='instagram'
                  AND channel_id=%s AND conversation_id=%s AND input_hash=%s LIMIT 1""",
                (auth['tenant'],auth['view_channel'],auth['view_conversation'],source_hash))
    row=cur.fetchone()
    if row and row['status']!='completed':
        raise TenantLinearError('transcription_in_progress_or_unknown',409)
    return row


def execute(profile,proof,data):
    from tenant_chat_ai_schema import ensure_schema as ensure_chat
    from tenant_ai_spend_budget import ensure_schema as ensure_budget
    if data['source_revision']!=proof.get('source_revision') or data['thread']!=proof.get('conversation_id'):
        raise TenantLinearError('external_route_changed',409)
    source_hash=digest(['instagram-asr',proof['source_revision'],proof['conversation_id'],data['message'],data['key']])
    request=data['request']
    revision=data['revision']
    with _connect() as conn:
        ensure_chat(conn)
        ensure_budget(conn)
        with conn.cursor() as cur:first=_authority(cur,profile,proof,revision)
    _content(profile,proof,data,verify=True)
    media=_content(profile,proof,data,verify=False)
    audio_hash=hashlib.sha256(media[0]).hexdigest()
    _content(profile,proof,data,verify=True)
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",('tenant-chat-ai:'+str(profile['tenant_id']),))
        auth=_authority(cur,profile,proof,revision)
        if first['config_version']!=auth['config_version']:
            raise TenantLinearError('ai_configuration_changed',409)
        prior=_receipt(cur,auth,request,source_hash)
        call_key='instagram-asr:'+(prior['request_id'] if prior else request)
        if prior:
            result=prior.get('result') or {}
            if result.get('audio_hash')!=audio_hash or not result.get('transcript'):
                raise TenantLinearError('audio_source_changed',409)
        else:
            api_key=_material(auth)
            _daily(cur,auth,request,source_hash)
            cur.execute("""UPDATE saas_chat_ai_runs SET result=%s::jsonb WHERE tenant_id=%s AND request_id=%s""",
                        (json.dumps({'operation':'transcription','agent_id':auth['agent_id'],'model':auth['model'],
                                     'source_revision':proof['source_revision'],'message':data['message'],'key':data['key']}),
                         auth['tenant'],request))
            reserve_media(cur,auth['tenant'],call_key,'dialog_audio_asr',auth['model'],'asr',1,track_uncapped=True)
    if prior:
        # Also recover a completed call whose earlier accounting transaction was interrupted.
        return _publish(auth,call_key,profile,proof,data,result['transcript'])
    # A durable sending receipt precedes the paid call. A timeout or crash will not re-dispatch it.
    try:
        raw,_=transcribe(api_key,auth['model'],*media,with_usage=True)
        transcript=_redact(raw)
        if not transcript:
            raise ValueError
    except Exception:
        with _connect() as conn,conn.cursor() as cur:
            cur.execute("UPDATE saas_chat_ai_runs SET status='unknown',updated_at=now() WHERE tenant_id=%s AND request_id=%s",
                        (auth['tenant'],request))
        settle_media(auth['tenant'],call_key,operation='asr',reserved_units=1,unknown=True)
        raise TenantLinearError('transcription_unconfirmed',503) from None
    with _connect() as conn,conn.cursor() as cur:
        cur.execute("""UPDATE saas_chat_ai_runs SET status='completed',result=result || %s::jsonb,updated_at=now()
                       WHERE tenant_id=%s AND request_id=%s AND status='sending'""",
                    (json.dumps({'audio_hash':audio_hash,'transcript':transcript}),auth['tenant'],request))
    return _publish(auth,call_key,profile,proof,data,transcript)


def _publish(auth,call_key,profile,proof,data,transcript):
    settle_media(auth['tenant'],call_key,operation='asr',attempted_units=1,reserved_units=1)
    _content(profile,proof,data,verify=True)
    with _connect() as conn,conn.cursor() as cur:
        current=_authority(cur,profile,proof,data['revision'])
        if current['config_version']!=auth['config_version']:
            raise TenantLinearError('ai_configuration_changed',409)
    return {'state':'ready','transcript':transcript}


def handler(member,origin):
    async def transcribe_audio(request):
        def reply(data,status=200):
            return web.json_response(data,status=status,headers=HEADERS)
        try:
            profile=await session_io.run(member,request)
            _origin(request,origin)
            _expected(request.query,profile)
            if request.method!='POST' or request.content_type!='application/json':
                raise ValueError
            data=json.loads(await body(request,8192))
            if not isinstance(data,dict) or set(data)!={'thread','source_revision','revision','request','message','key'}:
                raise ValueError
            if (len(request.query)!=len(set(request.query)) or set(request.query)-{
                    'expected_tenant_id','expected_user_id','thread','source_revision'}
                    or any(request.query[k]!=data[k] for k in ('thread','source_revision') if k in request.query)):
                raise ValueError
            for k,cap in (('thread',512),('message',1024),('request',36),('source_revision',64),('key',32)):
                if not isinstance(data[k],str) or not 1<=len(data[k])<=cap or any(ord(c)<33 for c in data[k]):
                    raise ValueError
            if (not re.fullmatch('[0-9a-f]{64}',data['source_revision']) or not re.fullmatch('[0-9a-f]{32}',data['key'])
                    or type(data['revision']) is not int or not 0<=data['revision']<2**63):
                raise ValueError
            data['request']=str(UUID(data['request']))
            from tenant_instagram_source import allowed
            if not allowed(profile,'update'):raise TenantLinearError('source_unavailable',404)
            remote=await _fetch(*target(profile,'dialogs'),{'known':data['thread'],'proof':'1'})
            proof=_route(profile,data,remote)
            return reply(await audio_io.run(execute,profile,proof,data))
        except TenantLinearError as error:
            return reply({'error':str(error)},error.status)
        except (HTTPException,OSError,ClientError,CapacityUnavailable,OperationalError):
            return reply({'error':'transcription_unavailable'},503)
        except (KeyError,ValueError,TypeError):
            return reply({'error':'invalid_request'},400)
    return transcribe_audio
