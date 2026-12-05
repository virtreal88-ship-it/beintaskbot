"""Employee-selected, bounded case submission through the existing extractor."""
import uuid
from tenant_platform import _connect
from tenant_linear_policy import TenantLinearError, identifier
from tenant_ai_group_coordination import group_jid
import tenant_knowledge_candidates_store as store

MAX_SUBMISSION_MESSAGES=30
_SUBMISSION_CAPABILITY=object()

def is_submission(profile):
    return isinstance(profile,dict) and profile.get('_case_submission_capability') is _SUBMISSION_CAPABILITY

def scoped(profile):
    return {**profile, '_case_submission_capability':_SUBMISSION_CAPABILITY}


def assignment(cur, tenant, channel, conversation, expected=None):
    if group_jid(conversation):
        from tenant_ai_group_coordination import lock_group, authority
        lock_group(cur,tenant,conversation)
        # The caller has already resolved this conversation on the requested
        # Connect route. Keep the group authority check bound to that channel:
        # a NULL channel can still hit the legacy quarantine path and reject a
        # valid, explicitly scoped group assignment.
        selected=authority(cur,tenant,channel,conversation,allow_stopped=True)
        if not selected:raise TenantLinearError('Сначала назначьте агента этому диалогу.',409)
        cur.execute('SELECT id AS agent_id,version,name FROM saas_ai_agents WHERE tenant_id=%s::uuid AND id=%s::uuid FOR SHARE',
                    (tenant,selected['primary_agent_id']))
        row=cur.fetchone()
        if row:row={**row,'revision':selected['revision']}
    else:
        cur.execute('''SELECT cs.agent_id,cs.revision,a.version,a.name FROM saas_ai_conversation_state cs
          JOIN saas_ai_agents a ON a.tenant_id=cs.tenant_id AND a.id=cs.agent_id
          WHERE cs.tenant_id=%s::uuid AND cs.provider='connect' AND cs.channel_id=%s AND cs.conversation_id=%s
            AND a.archived_at IS NULL AND a.role='primary'
          FOR SHARE OF cs,a''',(tenant,channel,conversation))
        row=cur.fetchone()
    if not row: raise TenantLinearError('Сначала назначьте агента этому диалогу.',409)
    value={'agent_id':str(row['agent_id']),'agent_version':int(row['version']),
           'assignment_revision':int(row['revision']),'agent_name':row['name']}
    if expected and any(value[k]!=expected.get(k) for k in ('agent_id','agent_version','assignment_revision')):
        raise TenantLinearError('Назначение агента изменилось. Обновите выбор.',409)
    return value


def preview(profile,data):
    if not isinstance(data,dict) or set(data)!={'channel_id','conversation_id'}:
        raise TenantLinearError('Некорректные параметры.')
    profile=scoped(profile)
    channel=identifier(data['channel_id']);conversation=data['conversation_id']
    with _connect() as conn:
        store.schema(conn)
        with conn.cursor() as cur:
            item=store.snapshot(cur,profile,{'channel_id':channel,'conversation_id':conversation})
            agent=assignment(cur,item['tenant'],channel,conversation)
            return {'agent':agent,'messages':[{'id':ref['id'],'role':ref['role'],'sender_name':meta.get('sender_name') or '', 'text':msg['text'],
                       'media_kind':ref.get('media_kind'),'message_type':meta['message_type'],
                       'happened_at':meta['happened_at']}
                    for ref,msg,meta in zip(item['refs'],item['messages'],item['preview_metadata'])],
                    'has_earlier':bool(item['next_before']),'max_messages':MAX_SUBMISSION_MESSAGES}


def validate(cur,profile,data,training):
    tenant,_,_,_,_,_=store.route(cur,profile,data)
    agent=assignment(cur,tenant,data['channel_id'],data['conversation_id'],training)
    full=store.snapshot(cur,profile,{k:v for k,v in data.items() if k!='message_ids'})
    ids=[r['id'] for r in full['refs']];selected=data['message_ids']
    if not selected or len(set(selected))!=len(selected):raise TenantLinearError('Выберите границы обращения.',400)
    try:start=ids.index(selected[0]);end=ids.index(selected[-1])
    except ValueError:raise TenantLinearError('Границы изменились. Обновите выбор.',409) from None
    if start>end or ids[start:end+1]!=selected:raise TenantLinearError('Выберите непрерывный фрагмент обращения.',409)
    from tenant_dialog_episode_cases import episode_id,training_cutoff
    episode=episode_id(profile)
    cutoff=training_cutoff(profile)
    key=store.digest(['accepted_episode_training' if cutoff else 'employee_episode_case' if episode else 'employee_case',tenant,data['channel_id'],data['conversation_id'],selected[0],selected[-1],agent['agent_id'],*([episode] if episode else [])])
    return {**agent,'submission_key':key,'first_message_id':selected[0],'last_message_id':selected[-1],**({'episode_id':episode} if episode else {}),
            **({'capture_until':cutoff.isoformat(),'pinned_agent_only':True} if cutoff else {})}


def submit(profile,data):
    required={'channel_id','conversation_id','message_ids','agent_id','agent_version','assignment_revision'}
    if not isinstance(data,dict) or set(data)-{'retry_request_id'}!=required or not isinstance(data['message_ids'],list):
        raise TenantLinearError('Некорректные параметры.')
    if type(data['agent_version']) is not int or type(data['assignment_revision']) is not int:
        raise TenantLinearError('Некорректная версия агента.')
    selected=[identifier(v) for v in data['message_ids']]
    if not 1<=len(selected)<=MAX_SUBMISSION_MESSAGES:raise TenantLinearError(f'Выберите от 1 до {MAX_SUBMISSION_MESSAGES} сообщений.')
    training={k:data[k] for k in ('agent_id','agent_version','assignment_revision')}
    training['agent_id']=identifier(training['agent_id'])
    from tenant_knowledge_candidates_service import analyze
    payload={'request_id':str(uuid.uuid4()),'channel_id':identifier(data['channel_id']),
       'conversation_id':data['conversation_id'],'message_ids':selected,'analysis_agent_id':training['agent_id'],
       'allow_external_media':False,'allow_paid_asr':False,'allow_vision':False}
    if 'retry_request_id' in data:payload['retry_of']=identifier(data['retry_request_id'])
    from tenant_operator_learning_retry import decorate
    result=analyze(scoped(profile),payload,training=training)
    return decorate(scoped(profile),result,_connect)



def submit_episode(profile,data):
    """Capture a server-bounded training draft, never a support case mutation."""
    required={'provider','channel_id','conversation_id','request_id'}
    if not isinstance(data,dict) or not required<=set(data) or set(data)-required-{'lead_id','source_revision'}:
        raise TenantLinearError('Некорректные параметры обучения.',400)
    provider=data['provider']
    if provider not in ('connect','kommo','instagram','tiktok','operator_widget'):
        raise TenantLinearError('Некорректный источник диалога.',400)
    if provider!='connect':
        raise TenantLinearError('training_source_not_attested',409)
    if 'source_revision' in data:
        raise TenantLinearError('Некорректный источник диалога.',400)
    channel,conversation=identifier(data['channel_id']),data['conversation_id']
    request=identifier(data['request_id'])
    if not isinstance(conversation,str) or not conversation or len(conversation)>180:
        raise TenantLinearError('Некорректный диалог.',400)
    lead=data.get('lead_id')
    if lead is not None and (type(lead) is not int or not 0<lead<2**63):
        raise TenantLinearError('Некорректный диалог.',400)
    from tenant_dialog_episode_cases import scoped as episode_scope, snapshot_rows
    from tenant_dialog_lifecycle import enabled, require_access, _row
    from tenant_operator_access import access, assert_route
    with _connect() as conn:
        store.schema(conn)
        with conn.cursor() as cur:
            tenant,actor,policy=access(cur,profile,'dialogs','update')
            # Capture at the command, before any waiting on a provider or the model.
            cur.execute('SELECT clock_timestamp() AS pressed_at')
            pressed=cur.fetchone()['pressed_at']
            if not enabled(cur,tenant):
                raise TenantLinearError('Сначала примите диалог в очереди сотрудников.',409)
            chosen=assert_route(cur,tenant,policy,provider,conversation,channel,lead)
            if chosen['conversation_id']!=conversation or str(chosen['connect_channel_id'])!=channel:
                raise TenantLinearError('Диалог изменился. Откройте его заново.',409)
            require_access(cur,tenant,actor,provider,channel,conversation,owner=policy.profile.get('role')=='owner')
            work=_row(cur,tenant,channel,conversation) or {}
            if not work.get('id') or work.get('state') not in ('accepted','closed','dismissed') or work.get('operator_id')!=actor:
                raise TenantLinearError('Сначала примите диалог.',409)
            selected=str(work['id'])
            # Namespace the UI click ID to the authorized tenant/employee/route.
            request=str(uuid.uuid5(uuid.UUID(tenant),f'accepted-episode-training:{actor}:{channel}:{conversation}:{request}'))
            cur.execute("SELECT route FROM saas_knowledge_extractions WHERE tenant_id=%s AND id=%s",(tenant,request))
            previous=(cur.fetchone() or {}).get('route') or {}
            prior=previous.get('training_target') or {}
            if prior:
                if prior.get('episode_id')!=selected or prior.get('pinned_agent_only') is not True:
                    raise TenantLinearError('Запрос относится к предыдущему принятию диалога.',409)
                from datetime import datetime
                pressed=datetime.fromisoformat(prior['capture_until'])
            internal={**episode_scope(profile,selected),'_episode_training_cutoff':pressed}
            store.authorize(cur,internal)
            training=assignment(cur,tenant,channel,conversation,prior)
            if not prior:
                packed={'channel_id':channel,'conversation_id':conversation,'history_mode':'channel'}
                rows=snapshot_rows(cur,internal,packed,chosen)
                ids=[str(item['id']) for item in reversed(rows)]
                payload={**packed,'request_id':request,'provider':'connect','message_ids':ids,
                         'analysis_agent_id':training['agent_id'],'allow_external_media':False,
                         'allow_paid_asr':False,'allow_vision':False}
        conn.commit()
    if prior:
        return {**store.request_detail(internal,request),'agent_name':training['agent_name'],'already_submitted':True}
    from tenant_knowledge_candidates_service import analyze
    result=analyze(internal,payload,training=training)
    return {**result,'agent_name':training['agent_name']}
