"""Typed bridge from an attested external window to knowledge-case evidence.

No external row is written into the local CRM message table. Raw provider text
is discarded after redaction and does not appear in the persisted evidence
manifest. Review must obtain the same authorized window again.
"""
from dataclasses import dataclass
import re
import uuid
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Mapping

from tenant_knowledge_candidates_policy import EXTERNAL_TRAINING_PROVIDERS, MAX_CONTEXT, redact
from tenant_knowledge_candidates_store import digest
from tenant_linear_policy import TenantLinearError

_ANCHOR_FIELDS = (
    'tenant','actor','provider','channel_id','conversation_id','source_revision',
    'acceptance_id','accepted_us','work_revision','agent_id','agent_name','agent_version',
    'assignment_id','assignment_revision','cutoff_us',
)
_SEAL = object()


@dataclass(frozen=True)
class ExternalEvidence:
    _capability: object
    anchor: Mapping
    messages: tuple
    refs: tuple
    window_digest: str
    _proof: Mapping | None = None

    def saved_manifest(self):
        if self._capability is not _SEAL:
            raise TenantLinearError('training_window_unavailable',409)
        return {'schema':1,'anchor':dict(self.anchor),'refs':[dict(r) for r in self.refs],
                'window_digest':self.window_digest}


def _seal(captured, *, names=()):
    """Accept only the output of an already-authorized private adapter."""
    anchor=captured['anchor']
    if (set(anchor)!=_fields(anchor.get('provider')) or anchor['provider'] not in EXTERNAL_TRAINING_PROVIDERS
            or not re.fullmatch(r'[a-f0-9]{64}',anchor['source_revision'])):
        raise TenantLinearError('training_window_unavailable',409)
    scope=[anchor[key] for key in ('provider','channel_id','conversation_id','source_revision')]
    namespace=uuid.UUID(anchor['tenant'])
    messages=[]
    refs=[]
    size=0
    for i,row in enumerate(captured['messages'],1):
        body=row['body']
        if len(body)>60000:
            raise TenantLinearError('training_window_unavailable',413)
        # Provider IDs are never sent to the model or treated as local message IDs.
        ref_id=str(uuid.uuid5(namespace,digest(['external-training',*scope,row['id']])))
        clean=redact(body,names,max_chars=60000)
        size+=len(clean.encode())
        if size>MAX_CONTEXT:
            raise TenantLinearError('training_window_unavailable',413)
        role=row['role']
        messages.append({'ref':f'm{i}','role':role,'text':clean})
        refs.append({'id':ref_id,'provider':anchor['provider'],'channel_id':anchor['channel_id'],
                     'role':role,'timestamp_us':row['ts'],'first_seen_us':row['first_seen_us'],
                     'message_digest':digest([*scope,row['id'],role,body])})
    if not any(r['role']=='customer' for r in refs):
        raise TenantLinearError('training_window_unavailable',409)
    return ExternalEvidence(_SEAL,MappingProxyType(dict(anchor)),
                            tuple(MappingProxyType(m) for m in messages),
                            tuple(MappingProxyType(r) for r in refs),captured['digest'],
                            MappingProxyType(dict(captured.get('proof') or {})))


async def instagram_snapshot(profile,data,*,cutoff=None,names=()):
    from tenant_instagram_training_capture import capture
    fresh=await capture(profile,data,cutoff=cutoff)
    return _seal(fresh,names=names)


def _fields(provider):
    return set(_ANCHOR_FIELDS)|({'lead_id'} if provider=='operator_widget' else {'click_receipt'} if provider=='tiktok' else set())


def _seal_instagram(captured, *, names=()):
    if captured.get('anchor',{}).get('provider')!='instagram':
        raise TenantLinearError('training_window_unavailable',409)
    return _seal(captured,names=names)


def widget_snapshot(cur,profile,route,*,cutoff):
    from tenant_instagram_training_capture import _micros
    from tenant_widget_training_window import read_window
    window=read_window(cur,profile,route,cutoff=cutoff)
    anchor={'tenant':str(profile['tenant_id']),'actor':int(profile['telegram_id']),
        **{k:route[k] for k in ('provider','channel_id','conversation_id','lead_id','source_revision')},
        'acceptance_id':window['acceptance_id'],'accepted_us':_micros(window['accepted_at']),
        'work_revision':window['acceptance_revision'],'cutoff_us':_micros(cutoff),**window['assignment']}
    messages=[{'id':str(row['mid']),'body':row['body'],'role':row['role'],
               'ts':_micros(row['at']),'first_seen_us':_micros(row['first_seen_at'])} for row in window['messages']]
    return _seal({'anchor':anchor,'messages':messages,
                  'digest':digest([[row[k] for k in ('id','role','ts','first_seen_us','body')] for row in messages]),
                  'proof':{'lead_id':route['lead_id']}})


def _load_widget_snapshot(profile,route,cutoff):
    from tenant_knowledge_candidates_store import _connect
    with _connect() as conn,conn.cursor() as cur:
        return widget_snapshot(cur,profile,route,cutoff=cutoff)


def verify_saved_manifest(saved, fresh):
    if type(fresh) is not ExternalEvidence or fresh.saved_manifest()!=saved:
        raise TenantLinearError('training_window_changed',409)
    return fresh

def attached(profile):
    value=profile.get('_external_training_evidence') if isinstance(profile,dict) else None
    return value if type(value) is ExternalEvidence and value._capability is _SEAL else None


def scope_submission(profile, fresh):
    from tenant_operator_case_submission import scoped
    if type(fresh) is not ExternalEvidence or fresh._capability is not _SEAL:
        raise TenantLinearError('training_window_unavailable',409)
    return {**scoped(profile),'_external_training_evidence':fresh}


def route_authority(cur,profile,command):
    """A private capability is necessary but never sufficient without current ACL."""
    from tenant_instagram_training_capture import validate_anchor
    from tenant_knowledge_candidates_policy import language
    from tenant_knowledge_candidates_store import authorize

    fresh=attached(profile)
    if fresh is None or not fresh._proof:
        raise TenantLinearError('training_source_not_attested',409)
    anchor=fresh.anchor
    if any(command.get(key)!=anchor[key] for key in ('provider','channel_id','conversation_id')):
        raise TenantLinearError('training_window_changed',409)
    route={k:anchor[k] for k in ('provider','channel_id','conversation_id')}
    if anchor['provider']=='operator_widget':
        if 'lead_id' in command and command['lead_id']!=anchor['lead_id']:
            raise TenantLinearError('training_window_changed',409)
        route['lead_id']=anchor['lead_id']
    tenant,actor,policy=authorize(cur,profile)
    if tenant!=anchor['tenant']:
        raise TenantLinearError('training_window_changed',409)
    if is_review(profile):
        require_reviewer_route(cur,profile,route,dict(fresh._proof))
    elif actor!=anchor['actor']:
        raise TenantLinearError('training_window_changed',409)
    original={'tenant_id':anchor['tenant'],'telegram_id':anchor['actor']}
    cutoff=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=anchor['cutoff_us'])
    effective=original if is_review(profile) else profile
    if anchor['provider']=='operator_widget':
        checked=widget_snapshot(cur,effective,{**route,'source_revision':anchor['source_revision']},cutoff=cutoff)
        verify_saved_manifest(fresh.saved_manifest(),checked)
    elif anchor['provider']=='tiktok':
        from tenant_tiktok_training_capture import validate_anchor as validate_tiktok
        if validate_tiktok(cur,effective,{**route,'source_revision':anchor['source_revision']},dict(fresh._proof))!=dict(anchor):
            raise TenantLinearError('training_window_changed',409)
    elif validate_anchor(cur,effective,route,dict(fresh._proof),cutoff)!=dict(anchor):
        raise TenantLinearError('training_window_changed',409)
    binding={**route,'language':language(command.get('language'),profile),'history_mode':'channel',
             'source_revision':anchor['source_revision'],'ticket_id':None}
    chosen={'conversation_id':route['conversation_id'],'channel_id':route['channel_id']}
    return tenant,actor,policy,chosen,binding,None


def extraction_snapshot(cur,profile,command):
    if is_review(profile):
        raise TenantLinearError('training_source_not_attested',409)
    tenant,actor,_,chosen,binding,_=route_authority(cur,profile,command)
    fresh=attached(profile)
    anchor=fresh.anchor
    target={k:anchor[k] for k in ('agent_id','agent_version','agent_name','assignment_id','assignment_revision')}
    target.update(episode_id=anchor['acceptance_id'],pinned_agent_only=True,
                  capture_until=(datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=anchor['cutoff_us'])).isoformat(),
                  submission_key=digest(['external-accepted-training',tenant,binding['provider'],
                      binding['channel_id'],binding['conversation_id'],anchor['source_revision'],
                      anchor['acceptance_id'],anchor['agent_id'],fresh.window_digest]))
    cur.execute("""SELECT a.instructions,a.language,a.style,s.company_instructions
        FROM saas_ai_agents a JOIN saas_ai_agent_settings s USING(tenant_id)
        WHERE a.tenant_id=%s::uuid AND a.id=%s::uuid AND a.version=%s AND a.archived_at IS NULL
        AND a.enabled AND a.role='primary' AND s.enabled AND NOT s.emergency_stop FOR SHARE OF a,s""",
        (tenant,anchor['agent_id'],anchor['agent_version']))
    context=cur.fetchone()
    if not context:
        raise TenantLinearError('training_window_changed',409)
    context={**context,'agent_id':anchor['agent_id'],'external_binding':{
        k:anchor[k] for k in ('source_revision','work_revision','agent_id','agent_name','agent_version','assignment_id','assignment_revision')}}
    return {'tenant':tenant,'actor':actor,'route':{**binding,'external_training_manifest':fresh.saved_manifest()},
            'refs':[dict(row) for row in fresh.refs],'messages':[dict(row) for row in fresh.messages],
            'next_before':None,'ticket':None,'training':target},context


def read_attested(cur,profile,extraction):
    route=extraction['route']
    route_authority(cur,profile,route)
    fresh=verify_saved_manifest(route.get('external_training_manifest'),attached(profile))
    if [dict(ref) for ref in fresh.refs]!=extraction['source_refs']:
        raise TenantLinearError('training_window_changed',409)
    selected=extraction.get('_candidate_source_ids')
    return [{'id':ref['id'],'channel_id':ref['channel_id'],'provider':ref['provider'],
             'conversation_id':route['conversation_id'],'text':msg['text'],'role':ref['role'],
             'happened_at':(datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=ref['timestamp_us'])).isoformat()}
            for ref,msg in zip(fresh.refs,fresh.messages) if selected is None or ref['id'] in selected]

_REVIEW = object()


def is_review(profile):
    return attached(profile) is not None and profile.get('_external_training_review') is _REVIEW


def require_reviewer_route(cur,profile,route,proof):
    if route['provider']=='operator_widget':
        from tenant_operator_access import access
        from tenant_operator_widget_queue import guard,source
        tenant,_,policy=access(cur,profile,'dialogs','view')
        current=source(cur,policy.profile)
        if (policy.profile.get('role')!='owner' or current!=(route['channel_id'],True)
                or not guard(cur,tenant).enforced):
            raise TenantLinearError('Карточка не найдена.',404)
        return
    if route['provider']=='tiktok':
        from tenant_operator_access import access
        from tenant_external_dialog_route import require_source
        _,_,policy=access(cur,profile,'dialogs','view')
        if policy.profile.get('role')!='owner':
            raise TenantLinearError('Карточка не найдена.',404)
        require_source(policy.profile,route)
        return
    from tenant_instagram_work import principal,require_route
    from tenant_external_dialog_route import require_source
    tenant,actor,current=principal(cur,profile,'view')
    if current.get('role')!='owner':
        raise TenantLinearError('Карточка не найдена.',404)
    require_source(current,route)
    if tenant!=str(profile['tenant_id']) or actor!=int(profile['telegram_id']):
        raise TenantLinearError('training_window_changed',409)
    require_route(cur,current,route['conversation_id'],proof['peer_id'],proof['generation'])


def _review_metadata(profile,candidate_id):
    from tenant_knowledge_candidates_store import _connect,authorize,schema
    from tenant_linear_policy import identifier
    with _connect() as conn:
        schema(conn)
        with conn.cursor() as cur:
            tenant,_,policy=authorize(cur,profile)
            cur.execute("""SELECT e.route FROM saas_knowledge_candidates c
              JOIN saas_knowledge_extractions e ON (e.tenant_id,e.id)=(c.tenant_id,c.extraction_id)
              WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid""",(tenant,identifier(candidate_id)))
            row=cur.fetchone()
            if row is None:
                raise TenantLinearError('Карточка не найдена.',404)
            if row['route'].get('provider') not in EXTERNAL_TRAINING_PROVIDERS:
                return None
            if policy.profile.get('role')!='owner':
                raise TenantLinearError('Карточка не найдена.',404)
            if row['route']['provider']=='operator_widget':
                require_reviewer_route(cur,profile,row['route'],{})
            else:
                from tenant_external_dialog_route import require_source
                require_source(policy.profile,row['route'])
            return row['route']


def _check_reviewer(profile,route,proof):
    from tenant_knowledge_candidates_store import _connect,authorize
    with _connect() as conn,conn.cursor() as cur:
        authorize(cur,profile)
        require_reviewer_route(cur,profile,route,proof)


async def read_for_candidate(profile,candidate_id):
    """Resolve external evidence before entering the knowledge review transaction."""
    import asyncio
    from tenant_external_dialog_route import verify
    stored=await asyncio.to_thread(_review_metadata,profile,candidate_id)
    if stored is None:
        return profile
    saved=stored.get('external_training_manifest') or {}
    anchor=saved.get('anchor') or {}
    if (set(anchor)!=_fields(anchor.get('provider')) or anchor['tenant']!=str(profile['tenant_id'])
            or any(anchor[k]!=stored.get(k) for k in ('provider','channel_id','conversation_id','source_revision'))):
        raise TenantLinearError('training_window_changed',409)
    route={k:stored[k] for k in ('provider','channel_id','conversation_id','source_revision')}
    if route['provider']=='operator_widget':
        route['lead_id']=anchor['lead_id']
        if stored.get('lead_id')!=route['lead_id']:
            raise TenantLinearError('training_window_changed',409)
        await asyncio.to_thread(_check_reviewer,profile,route,{})
    else:
        current=await verify(profile,{k:route[k] for k in ('provider','channel_id','conversation_id')}|{'lead_id':0})
        if current['source_revision']!=route['source_revision']:
            raise TenantLinearError('training_window_changed',409)
        await asyncio.to_thread(_check_reviewer,profile,route,current)
    # Capture authorizes the original employee and fences the same acceptance.
    # No employee submission capability is passed to the reviewer.
    original=await asyncio.to_thread(_current_original,anchor['tenant'],anchor['actor'])
    cutoff=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=anchor['cutoff_us'])
    if route['provider']=='operator_widget':
        fresh=await asyncio.to_thread(_load_widget_snapshot,original,route,cutoff)
    elif route['provider']=='tiktok':
        from tenant_tiktok_training_capture import snapshot
        fresh=await snapshot(original,route,receipt_id=anchor['click_receipt'])
    else:
        fresh=await instagram_snapshot(original,route,cutoff=cutoff)
    verify_saved_manifest(saved,fresh)
    return {**profile,'_external_training_evidence':fresh,'_external_training_review':_REVIEW}

def _current_original(tenant,actor):
    from tenant_knowledge_candidates_store import _connect
    from tenant_scoped_access_store import read_access_profile
    with _connect() as conn,conn.cursor() as cur:
        current=read_access_profile(cur,tenant,actor)
        if not current or not current.get('active') or current.get('tenant_status')!='active':
            raise TenantLinearError('training_window_changed',409)
        return {**current,'tenant_id':tenant,'telegram_id':actor}


def _load_submission(profile, command, request_id):
    from tenant_knowledge_candidates_store import _connect, authorize, schema
    from tenant_operator_case_submission import scoped
    with _connect() as conn:
        schema(conn)
        with conn.cursor() as cur:
            tenant,actor,_=authorize(cur,scoped(profile))
            cur.execute("""SELECT route FROM saas_knowledge_extractions
              WHERE tenant_id=%s::uuid AND id=%s::uuid""",(tenant,request_id))
            previous=cur.fetchone()
            if not previous:
                return None
            saved=previous['route'].get('external_training_manifest') or {}
            anchor=saved.get('anchor') or {}
            if (set(anchor)!=_fields(anchor.get('provider')) or anchor['tenant']!=tenant or anchor['actor']!=actor
                    or any(anchor[key]!=command[key] for key in command)):
                raise TenantLinearError('training_window_changed',409)
            return saved


async def submit_instagram(profile,data,*,received_at):
    import asyncio
    from tenant_external_dialog_route import route_key
    from tenant_knowledge_candidates_service import analyze
    from tenant_linear_policy import identifier
    required={'provider','channel_id','conversation_id','request_id','source_revision'}
    if (not isinstance(data,dict) or set(data)-{'lead_id'}!=required
            or data.get('lead_id',0)!=0 or type(data.get('lead_id',0)) is not int
            or not isinstance(data['source_revision'],str)
            or not re.fullmatch(r'[a-f0-9]{64}',data['source_revision'])):
        raise TenantLinearError('training_window_unavailable',400)
    command=route_key({k:data.get(k,0) for k in ('provider','channel_id','conversation_id','lead_id')})
    command.pop('lead_id')
    if command['provider']!='instagram':
        raise TenantLinearError('training_source_not_attested',409)
    request_id=str(uuid.uuid5(uuid.UUID(str(profile['tenant_id'])),digest([
        'instagram-training-click',int(profile['telegram_id']),command['channel_id'],
        command['conversation_id'],identifier(data['request_id'])])))
    command['source_revision']=data['source_revision']
    saved=await asyncio.to_thread(_load_submission,profile,command,request_id)
    if saved:
        cutoff=datetime(1970,1,1,tzinfo=timezone.utc)+timedelta(microseconds=saved['anchor']['cutoff_us'])
    else:
        cutoff=received_at
    fresh=await instagram_snapshot(profile,command,cutoff=cutoff)
    if saved:
        verify_saved_manifest(saved,fresh)
    request={k:command[k] for k in ('provider','channel_id','conversation_id')}
    reply=await asyncio.to_thread(analyze,scope_submission(profile,fresh),{**request,'request_id':request_id})
    # The submitting operator needs only the receipt, not a privileged case read.
    # In particular do not return redacted transcript, draft or gateway scope.
    receipt=reply['request']
    return {'request':{key:receipt[key] for key in ('id','status','execution_status') if key in receipt},
            'candidate_count':len(reply.get('candidates',())),
            'agent_name':fresh.anchor['agent_name'],'already_submitted':saved is not None}


def _pin_widget(profile,command,click,received_at):
    from tenant_knowledge_candidates_store import _connect
    from tenant_widget_training_window import pin_click
    with _connect() as conn,conn.cursor() as cur:
        return pin_click(cur,profile,command,click,received_at=received_at)


async def submit_widget(profile,data,*,received_at):
    import asyncio
    from tenant_knowledge_candidates_service import analyze
    from tenant_linear_policy import identifier
    required={'provider','channel_id','conversation_id','lead_id','request_id'}
    if (not isinstance(data,dict) or set(data)!=required or data['provider']!='operator_widget'
            or type(data['lead_id']) is not int or not 0<data['lead_id']<2**63
            or not isinstance(data['conversation_id'],str) or not 1<=len(data['conversation_id'])<=180):
        raise TenantLinearError('training_window_unavailable',400)
    command={k:data[k] for k in ('provider','conversation_id','lead_id')}
    command['channel_id']=identifier(data['channel_id'])
    # Server-derived, locked source revision. A browser cannot select a generation.
    def route():
        from tenant_knowledge_candidates_store import _connect
        from tenant_operator_widget_queue import authorized
        from tenant_widget_agent_assignment import scope_revision
        with _connect() as conn,conn.cursor() as cur:
            authorized(cur,profile,command,update=True,require_provider_write=False,local_comment=True)
            return scope_revision(cur,str(profile['tenant_id']),command['channel_id'],command['lead_id'],command['conversation_id'])
    command['source_revision']=await asyncio.to_thread(route)
    key,cutoff=await asyncio.to_thread(_pin_widget,profile,command,identifier(data['request_id']),received_at)
    try:
        fresh=await asyncio.to_thread(_load_widget_snapshot,profile,command,cutoff)
    except TenantLinearError as error:
        if str(error)=='training_widget_waiting_for_head':
            return {'request':{'status':'waiting_for_history'},'candidate_count':0}
        raise
    saved=await asyncio.to_thread(_load_submission,profile,command,key)
    if saved:
        verify_saved_manifest(saved,fresh)
    request={k:command[k] for k in ('provider','channel_id','conversation_id')}
    reply=await asyncio.to_thread(analyze,scope_submission(profile,fresh),{**request,'request_id':key})
    receipt=reply['request']
    return {'request':{key:receipt[key] for key in ('id','status','execution_status') if key in receipt},
            'candidate_count':len(reply.get('candidates',())),
            'agent_name':fresh.anchor['agent_name'],'already_submitted':saved is not None}


async def submit_tiktok(profile,data,*,received_at):
    import asyncio
    from tenant_external_dialog_route import route_key
    from tenant_instagram_training_capture import _micros
    from tenant_knowledge_candidates_service import analyze
    from tenant_linear_policy import identifier
    from tenant_tiktok_training_capture import snapshot
    required={'provider','channel_id','conversation_id','request_id','source_revision','lead_id'}
    if (not isinstance(data,dict) or set(data)!=required or type(data['lead_id']) is not int or data['lead_id']!=0
            or data['provider']!='tiktok' or not isinstance(data['source_revision'],str)
            or not re.fullmatch(r'[a-f0-9]{64}',data['source_revision'])):
        raise TenantLinearError('training_window_unavailable',400)
    route=route_key({k:data[k] for k in ('provider','channel_id','conversation_id','lead_id')})
    route['source_revision']=data['source_revision']
    try:
        fresh=await snapshot(profile,route,click=identifier(data['request_id']),received_us=_micros(received_at))
    except TenantLinearError as error:
        if str(error)=='training_tiktok_waiting_for_history':
            return {'request':{'status':'waiting_for_history'},'candidate_count':0}
        raise
    request_id=fresh.anchor['click_receipt']
    lookup={k:route[k] for k in ('provider','channel_id','conversation_id','source_revision')}
    saved=await asyncio.to_thread(_load_submission,profile,lookup,request_id)
    if saved:
        verify_saved_manifest(saved,fresh)
    request={k:route[k] for k in ('provider','channel_id','conversation_id')}
    reply=await asyncio.to_thread(analyze,scope_submission(profile,fresh),{**request,'request_id':request_id})
    receipt=reply['request']
    return {'request':{key:receipt[key] for key in ('id','status','execution_status') if key in receipt},
            'candidate_count':len(reply.get('candidates',())),
            'agent_name':fresh.anchor['agent_name'],'already_submitted':saved is not None}
