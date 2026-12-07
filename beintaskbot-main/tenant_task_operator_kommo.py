"""Tenant-, account- and generation-scoped Operator binding for cached Kommo tasks."""
import json
import uuid

import tenant_beinsystems_operator as operator
from tenant_beinsystems_operator_access import dialogue_chooser_enabled
from tenant_crm_queries import task_filters
from tenant_crm_relation_identity import current_binding, lock_read_binding
from tenant_kommo_board_provenance import revisions
from tenant_policy import TenantPolicy, positive_id
from tenant_tasks import in_scope


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_operator_kommo_task_accounts (
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      account_id TEXT NOT NULL, connection_generation TEXT NOT NULL,
      kommo_task_id BIGINT NOT NULL CHECK (kommo_task_id>0),
      company_ref JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
      PRIMARY KEY (tenant_id, account_id, connection_generation, kommo_task_id))""")


def eligible(cur, profile, task_id, *, write):
    tenant,actor=operator._tenant(profile),int(profile['telegram_id'])
    if write:
        binding=current_binding(cur,tenant)
    else:
        # Match reconnect's tenant -> integration row lock order.
        from tenant_crm_native_tasks import _tenant
        _tenant(cur,tenant,lock=True)
        binding=lock_read_binding(cur,tenant)
    if not binding:
        raise operator.OperatorError('Подключение Kommo изменилось.',409)
    where,params=task_filters(tenant_id=tenant)
    cur.execute(f'''SELECT raw,text,kommo_lead_id FROM saas_crm_tasks
      WHERE {where} AND kommo_task_id=%s'''+(' FOR UPDATE' if write else ' FOR SHARE'),[*params,int(task_id)])
    row=cur.fetchone()
    current=operator._current_profile(cur,tenant,actor)
    policy=TenantPolicy(current)
    if (not dialogue_chooser_enabled(tenant) or not policy.kommo_task_access()
            or current.get('tenant_status')!='active' or not policy.allows_action('operator_data','view')):
        raise operator.OperatorError('Данные компании недоступны.',403)
    if not row or task_id not in revisions(cur,tenant,'tasks',[task_id],binding,{task_id:row['raw']},lock_proof=True):
        raise operator.OperatorError('Задача недоступна.',404)
    where,params=task_filters(tenant_id=tenant,scope=policy.kommo_task_scope())
    cur.execute(f'SELECT 1 FROM saas_crm_tasks WHERE {where} AND kommo_task_id=%s',[*params,int(task_id)])
    if not cur.fetchone():
        raise operator.OperatorError('Задача недоступна.',404)
    task_scope=policy.task_scope()
    can_manage=bool(task_scope['kind']=='all' or
        (task_scope['kind']=='marker' and task_scope['marker'] in str(row.get('text') or '')))
    if task_scope['kind']=='pipelines' and (lead_id:=positive_id(row.get('kommo_lead_id'))):
        cur.execute("""SELECT pipeline_id,status_id,raw FROM saas_crm_deals
            WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL FOR SHARE""",(tenant,lead_id))
        lead=cur.fetchone()
        can_manage=bool(lead and in_scope(policy,lead) and str(lead_id) in
            revisions(cur,tenant,'leads',[lead_id],binding,{str(lead_id):lead['raw']},lock_proof=True))
    can_manage=bool(can_manage and policy.allows_action('tasks','update')
                    and policy.action_scope('tasks','update') in (None,'all'))
    scope=(binding.account_id,binding.connection_generation)
    cur.execute("""SELECT company_ref FROM saas_operator_kommo_task_accounts
        WHERE tenant_id=%s::uuid AND account_id=%s AND connection_generation=%s AND kommo_task_id=%s""",
        (tenant,*scope,int(task_id)))
    selected=cur.fetchone()
    if binding!=current_binding(cur,tenant,lock=False):
        raise operator.OperatorError('Подключение Kommo изменилось.',409)
    return tenant,actor,policy,{'kommo_scope':scope,'operator_company_ref':selected['company_ref'] if selected else None},can_manage


def save(cur,tenant,actor,task_id,row,value):
    account,generation=row['kommo_scope']
    cur.execute("""INSERT INTO saas_operator_kommo_task_accounts
         (tenant_id,account_id,connection_generation,kommo_task_id,company_ref)
      VALUES (%s::uuid,%s,%s,%s,%s::jsonb)
      ON CONFLICT (tenant_id,account_id,connection_generation,kommo_task_id) DO UPDATE
      SET company_ref=EXCLUDED.company_ref,updated_at=clock_timestamp()""",
      (tenant,account,generation,int(task_id),json.dumps(value or {})))
    cur.execute("""INSERT INTO saas_tenant_audit_events
        (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
        VALUES(%s::uuid,%s::uuid,%s,%s,'kommo_task',%s,'{}'::jsonb)""",
        (str(uuid.uuid4()),tenant,actor,'operator_company_selected' if value else 'operator_company_removed',task_id))

