"""Explicit owner assignment on one currently accepted website-widget route."""
from hashlib import sha256
from uuid import UUID

from tenant_linear_policy import TenantLinearError, identifier


def scope_revision(cur,tenant,instance,lead,conversation,*,fresh=False):
    # Match the current connection generation; never accept a cached instance
    # by itself as proof of a live source binding.
    cur.execute("""SELECT s.generation FROM saas_widget_sources s JOIN saas_tenant_integrations i ON i.tenant_id=s.tenant_id
      AND i.provider='beinsystems_operator' AND i.status='connected'
      AND i.metadata->>'generation'=s.generation AND i.metadata->>'connection_instance_id'=s.instance::text
      WHERE s.tenant_id=%s::uuid AND s.instance=%s::uuid
      AND (NOT %s OR s.refreshed_at BETWEEN now()-interval '2 minutes' AND now()) FOR SHARE OF s,i""",
      (tenant,instance,fresh))
    row=cur.fetchone()
    if not row:
        raise TenantLinearError('Источник недоступен.',409)
    return sha256(f"{row['generation']}:{lead}:{conversation}".encode()).hexdigest()


def binding(cur, tenant, source_revision, conversation, *, lock=False):
    cur.execute("""SELECT agent_id::text,agent_assignment_id::text,state,reason,revision
      FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='operator_widget'
      AND channel_id=%s AND conversation_id=%s""" + (' FOR UPDATE' if lock else ' FOR SHARE'),
      (tenant,source_revision,conversation))
    return cur.fetchone() or {}


def manage(cur,profile,data,*,write=False):
    from tenant_ai_agents_store import _audit
    from tenant_ai_source_scope import matching_scope
    from tenant_dialog_access import require_independent_ai
    from tenant_operator_access import access
    from tenant_operator_widget_queue import authorized
    from tenant_operator_widget_sync import scope

    tenant,actor,policy=access(cur,profile,'dialogs',action='update')
    if policy.profile.get('role')!='owner':
        raise TenantLinearError('Назначение агента виджета доступно только владельцу.',403)
    require_independent_ai(policy,management=True)
    conversation=data.get('conversation_id')
    if (data.get('provider')!='operator_widget' or not isinstance(conversation,str)
            or not conversation or len(conversation)>180):
        raise TenantLinearError('Укажите конкретный диалог.',400)
    try:
        instance=str(UUID(str(data.get('channel_id'))))
        if type(data.get('lead_id')) not in (str,int):
            raise ValueError
        lead=int(data['lead_id'])
        if not 0<lead<2**63:
            raise ValueError
    except (ValueError,TypeError):
        raise TenantLinearError('Укажите конкретный диалог.',400) from None
    row,_,_=authorized(cur,profile,{'provider':'operator_widget','channel_id':instance,
        'lead_id':lead,'conversation_id':conversation},update=True,lock=write,
        require_provider_write=False,local_comment=True)
    if (scope(row)!=(tenant,instance,lead,conversation) or row['state']!='accepted'
            or row['operator_id']!=actor or not row['visible'] or row['upstream_status']!='open'):
        raise TenantLinearError('Назначение доступно в принятом диалоге.',409)
    source=scope_revision(cur,tenant,instance,lead,conversation,fresh=True)
    state=binding(cur,tenant,source,conversation,lock=write)
    rev=state.get('revision',0)
    current=state.get('agent_id')
    cur.execute("""SELECT id::text,name,mode,scopes FROM saas_ai_agents WHERE tenant_id=%s::uuid
      AND enabled AND archived_at IS NULL AND role='primary' ORDER BY name,id FOR SHARE""",(tenant,))
    agents=[{k:v for k,v in a.items() if k!='scopes'} for a in cur.fetchall()
            if matching_scope(a['scopes'],'operator_widget',instance)]
    stamp=f"{source}:{row['version']}"
    if not write:
        return {'allowed':bool(agents),'can_manage':True,'agents':agents,'current_agent_id':current,
                'revision':rev,'route_revision':stamp,'state':state.get('state','unmanaged')}
    agent=identifier(data['agent_id']) if data.get('agent_id') else None
    request=identifier(data.get('request_id'))
    if data.get('route_revision')!=stamp:
        raise TenantLinearError('Диалог изменился. Обновите его перед назначением.',409)
    if state.get('agent_assignment_id')==request:
        if current!=agent:
            raise TenantLinearError('Этот запрос уже использован для другого назначения.',409)
        return {'agent_id':current,'revision':rev,'state':state['state'],'replayed':True}
    if type(data.get('expected_revision')) is not int or data['expected_revision']!=rev:
        raise TenantLinearError('Диалог изменился. Обновите его перед назначением.',409)
    if agent and not any(a['id']==agent for a in agents):
        raise TenantLinearError('Агент недоступен для назначения в этот диалог.',409)
    if agent==current:
        return {'agent_id':current,'revision':rev,'state':state.get('state','unmanaged'),'unchanged':True}
    cur.execute("""INSERT INTO saas_ai_conversation_state
      (tenant_id,provider,channel_id,conversation_id,agent_id,agent_assignment_id,state,reason)
      VALUES(%s::uuid,'operator_widget',%s,%s,%s::uuid,%s::uuid,'paused','operator_agent_assigned')
      ON CONFLICT (tenant_id,provider,channel_id,conversation_id) DO UPDATE SET
      agent_id=EXCLUDED.agent_id,agent_assignment_id=EXCLUDED.agent_assignment_id,
      revision=saas_ai_conversation_state.revision+1,updated_at=now() RETURNING revision,state""",
      (tenant,source,conversation,agent,request))
    result=cur.fetchone()
    _audit(cur,tenant,actor,'ai_conversation_agent_configured','operator_widget_dialog',conversation,
           {'provider':'operator_widget','channel_id':instance,'source_revision':source,
            'lead_id':lead,'agent_id':agent,'request_id':request})
    return {**result,'agent_id':agent,'replayed':False,'automatic_replies_enabled':False}
