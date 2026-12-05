"""Attested TikTok assignment scope; no dialogue bodies and no publishing."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from tenant_linear_policy import TenantLinearError


@dataclass(frozen=True)
class AcceptedScope:
    tenant: str
    source: str
    thread: str
    actor: str
    generation: str
    peer: str
    work_revision: int
    accepted_us: int

    @property
    def source_revision(self):
        # This key is reserved for agent storage and does not substitute for
        # an independent browser read proof or a CRM document route revision.
        return self._digest(['agent-assignment',self.tenant,self.source,self.thread,self.generation,self.peer])

    @property
    def work_stamp(self):
        return self._digest([self.source_revision,self.actor,self.work_revision,self.accepted_us])

    @staticmethod
    def _digest(fields):
        return sha256(json.dumps(fields,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def normalize(tenant,source,thread,actor,row):
    if (not isinstance(thread,str) or not thread or len(thread)>180 or not isinstance(row,dict)
            or set(row)!={'thread','generation','peer','work_revision','accepted_us'} or row['thread']!=thread
            or not isinstance(row['generation'],str) or not re.fullmatch(r'[a-f0-9-]{16,64}',row['generation'])
            or not isinstance(row['peer'],str) or not re.fullmatch(r'[A-Za-z0-9_.]{1,64}',row['peer'])
            or any(type(row[key]) is not int or not 0<row[key]<2**63 for key in ('work_revision','accepted_us'))):
        raise TenantLinearError('ai_dialog_assignment_required',409)
    return AcceptedScope(str(tenant),str(source),thread,str(actor),row['generation'],row['peer'],
                         row['work_revision'],row['accepted_us'])


def binding(cur, accepted, *, lock=False):
    cur.execute("""SELECT agent_id::text,agent_assignment_id::text,state,revision
          FROM saas_ai_conversation_state WHERE tenant_id=%s::uuid AND provider='tiktok'
          AND channel_id=%s AND conversation_id=%s""" + (' FOR UPDATE' if lock else ' FOR SHARE'),
          (accepted.tenant,accepted.source_revision,accepted.thread))
    return cur.fetchone() or {}


def manage(cur,profile,data,accepted,*,write=False):
    """Only receive `accepted` from a fresh private gateway read, never JSON inputs."""
    from tenant_ai_agents_store import _audit
    from tenant_ai_source_scope import matching_scope
    from tenant_dialog_access import require_independent_ai
    from tenant_linear_policy import identifier
    from tenant_operator_access import access
    from tenant_tiktok_source import source_access, source_for

    tenant,actor,policy=access(cur,profile,'dialogs',action='update')
    if policy.profile.get('role')!='owner':
        raise TenantLinearError('ai_permission_required',403)
    require_independent_ai(policy,management=True)
    if (type(accepted) is not AcceptedScope or data.get('provider')!='tiktok'
            or not source_access(policy.profile,'update') or not accepted.source or source_for(tenant)!=accepted.source
            or (str(tenant),str(actor),data.get('channel_id'),data.get('conversation_id'))!=
            (accepted.tenant,accepted.actor,accepted.source,accepted.thread)):
        raise TenantLinearError('ai_dialog_assignment_required',409)
    if write:
        # Serialize competing initial assignments as well as existing rows.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                    ('tiktok-training-agent:'+accepted.source_revision,))
    state=binding(cur,accepted,lock=write)
    revision=state.get('revision',0)
    current=state.get('agent_id')
    cur.execute("""SELECT id::text,name,mode,scopes FROM saas_ai_agents WHERE tenant_id=%s::uuid
      AND enabled AND archived_at IS NULL AND role='primary' ORDER BY name,id FOR SHARE""",(tenant,))
    agents=[{k:v for k,v in row.items() if k!='scopes'} for row in cur.fetchall()
            if matching_scope(row['scopes'],'tiktok',accepted.source)]
    if not write:
        return {'allowed':bool(agents),'can_manage':True,'agents':agents,'current_agent_id':current,
                'revision':revision,'route_revision':accepted.work_stamp,'state':state.get('state','unmanaged')}
    if data.get('route_revision')!=accepted.work_stamp:
        raise TenantLinearError('Диалог изменился. Обновите его перед назначением.',409)
    agent=identifier(data['agent_id']) if data.get('agent_id') else None
    request=identifier(data.get('request_id'))
    if state.get('agent_assignment_id')==request:
        if current!=agent:
            raise TenantLinearError('Этот запрос уже использован для другого назначения.',409)
        return {'agent_id':current,'revision':revision,'state':state['state'],'replayed':True}
    if type(data.get('expected_revision')) is not int or data['expected_revision']!=revision:
        raise TenantLinearError('Диалог изменился. Обновите его перед назначением.',409)
    if agent and not any(row['id']==agent for row in agents):
        raise TenantLinearError('Агент недоступен для назначения в этот диалог.',409)
    if agent==current:
        return {'agent_id':current,'revision':revision,'state':state.get('state','unmanaged'),'unchanged':True}
    cur.execute("""INSERT INTO saas_ai_conversation_state
      (tenant_id,provider,channel_id,conversation_id,agent_id,agent_assignment_id,state,reason)
      VALUES(%s::uuid,'tiktok',%s,%s,%s::uuid,%s::uuid,'paused','operator_agent_assigned')
      ON CONFLICT (tenant_id,provider,channel_id,conversation_id) DO UPDATE SET
      agent_id=EXCLUDED.agent_id,agent_assignment_id=EXCLUDED.agent_assignment_id,
      revision=saas_ai_conversation_state.revision+1,updated_at=now() RETURNING revision,state""",
      (tenant,accepted.source_revision,accepted.thread,agent,request))
    result=cur.fetchone()
    _audit(cur,tenant,actor,'ai_conversation_agent_configured','tiktok_dialog',accepted.thread,
           {'provider':'tiktok','channel_id':accepted.source,'source_revision':accepted.source_revision,
            'work_revision':accepted.work_revision,'agent_id':agent,'request_id':request})
    return {**result,'agent_id':agent,'replayed':False,'automatic_replies_enabled':False}
