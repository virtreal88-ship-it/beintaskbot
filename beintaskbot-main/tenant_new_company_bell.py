"""Exact status-only receipts and current scope for the focused owner bell."""
from uuid import NAMESPACE_URL, uuid5
from tenant_new_company_activity_store import enabled, task_company_proof_sql
from tenant_new_company_priority import settings


def focus_owner(policy, tenant):
    return enabled(tenant) and policy.profile.get('role')=='owner' and policy.profile.get('tenant_status')=='active'


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_tiktok_incoming_bell_receipts(
      tenant_id uuid NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      id uuid NOT NULL,
      recipient_id bigint NOT NULL,
      source_id uuid NOT NULL,
      account_id text NOT NULL,
      incarnation uuid NOT NULL,
      conversation_id text NOT NULL,
      message_id text NOT NULL,
      PRIMARY KEY(tenant_id,id),
      UNIQUE(tenant_id,source_id,account_id,incarnation,conversation_id,message_id,recipient_id)
    )""")


def add_tiktok_incoming(cur, receiver, event, projection):
    tenant = receiver.tenant_id
    if not enabled(tenant) or not projection.live_observation or event.kind!='message.received':
        return
    item = event.item
    if item.direction!='incoming':
        return
    from tenant_zernio_dialog_read import _STAFF_MESSAGE_PROOF
    receipt = uuid5(NAMESPACE_URL, f'beinone:tiktok-bell:{tenant}:{receiver.source_id}:{receiver.account_id}:{receiver.incarnation}:{event.event_id}')
    cur.execute(f"""WITH recorded AS (
      INSERT INTO saas_tiktok_incoming_bell_receipts
        (tenant_id,id,recipient_id,source_id,account_id,incarnation,conversation_id,message_id)
      SELECT b.tenant_id,%s::uuid,owner.telegram_id,b.source_id,b.account_id,b.incarnation,
             m.conversation_id,m.platform_message_id
      FROM saas_zernio_tiktok_bindings b JOIN saas_tenants t ON t.id=b.tenant_id
      JOIN saas_tenant_members owner ON owner.tenant_id=t.id AND owner.telegram_id=t.owner_telegram_id
        AND owner.active AND owner.role='owner'
      JOIN saas_zernio_tiktok_messages m
        ON (m.tenant_id,m.source_id,m.account_id)=(b.tenant_id,b.source_id,b.account_id)
      WHERE (b.tenant_id,b.source_id,b.account_id,b.incarnation)=(%s::uuid,%s::uuid,%s,%s::uuid)
        AND b.state='active' AND t.status='active' AND m.direction='incoming'
        AND (m.conversation_id,m.platform_message_id)=(%s,%s)
        AND {_STAFF_MESSAGE_PROOF}
      ON CONFLICT DO NOTHING RETURNING id,tenant_id,recipient_id
    )
    INSERT INTO saas_tenant_notifications(id,tenant_id,telegram_id,event_key,title,body,target_url)
    SELECT id,tenant_id,recipient_id,'tiktok_incoming:'||id::text,'TikTok','Yeni mesaj','/app?view=dialogs'
    FROM recorded ON CONFLICT(id) DO NOTHING""",
        (receipt,tenant,receiver.source_id,receiver.account_id,receiver.incarnation,
         item.conversation_id,item.platform_message_id))


def tiktok_guard():
    return """EXISTS (
      SELECT 1 FROM saas_tiktok_incoming_bell_receipts r JOIN saas_zernio_tiktok_bindings b
        USING(tenant_id,source_id,account_id,incarnation)
      JOIN saas_tenants tt ON tt.id=r.tenant_id AND tt.owner_telegram_id=r.recipient_id
      WHERE r.tenant_id=p.tenant_id AND r.id=p.id AND r.recipient_id=p.telegram_id
        AND b.state='active' AND p.event_key='tiktok_incoming:'||r.id::text
    )"""


def focused_risk_proof(policy, event_alias='r', task_alias='t'):
    from tenant_native_task_access import read_where

    config = settings(policy.profile)
    if not config['enabled']:
        return 'FALSE', []
    # No durable Linear→company link is inferred from titles or issue text.
    if task_alias!='t':
        raise ValueError('Native task visibility SQL expects its fixed alias')
    task_scope,args=read_where(policy.profile)
    window = task_company_proof_sql(task_alias, config['days'])
    predicate = f"""{event_alias}.source_kind='crm_task' AND EXISTS (
      SELECT 1 FROM saas_crm_native_tasks {task_alias}
      LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
      WHERE t.tenant_id={event_alias}.tenant_id
        AND t.id=CASE WHEN {event_alias}.source_id ~ '^[0-9a-f]{{8}}(-[0-9a-f]{{4}}){{3}}-[0-9a-f]{{12}}$'
          THEN {event_alias}.source_id::uuid END AND t.status='open' AND ({task_scope}) AND ({window}))"""
    return predicate, args


def allow_internal_risk(cur, owner, event):
    from tenant_policy import TenantPolicy

    policy=TenantPolicy(owner)
    tenant=event['tenant_id']
    if not focus_owner(policy,tenant):
        return True
    if event.get('source_kind')!='crm_task':
        return False
    proof,args=focused_risk_proof(policy,'r','t')
    cur.execute(f"""SELECT 1 FROM saas_proactive_risk_alert_events r
      WHERE r.tenant_id=%s::uuid AND r.id=%s::uuid AND ({proof})""",(tenant,event['id'],*args))
    return bool(cur.fetchone())


def resolve_tiktok(cur, profile, notification_id):
    """Resolve the clicked receipt to the currently configured tenant route."""
    from tenant_linear_policy import TenantLinearError
    from tenant_zernio_dialog_api import ENABLED
    from tenant_zernio_dialog_read import _context, _rev, _STAFF_MESSAGE_PROOF
    from tenant_zernio_webhook import configured_receiver
    import os

    tenant, actor = str(profile['tenant_id']), profile['telegram_id']
    receiver = configured_receiver() if os.environ.get(ENABLED) == '1' else None
    if not receiver or str(receiver.tenant_id) != tenant:
        raise TenantLinearError('notification_unavailable', 404)
    scope, incarnation, _ = _context(cur, profile, receiver.source_id, receiver.account_id,
                                       receiver.incarnation, fresh_scope=receiver)
    cur.execute(f"""SELECT r.conversation_id FROM saas_tiktok_incoming_bell_receipts r
      JOIN saas_zernio_tiktok_bindings b USING(tenant_id,source_id,account_id,incarnation)
      JOIN saas_tenants t ON t.id=r.tenant_id AND t.owner_telegram_id=r.recipient_id
      JOIN saas_tenant_notifications n ON n.tenant_id=r.tenant_id AND n.id=r.id
        AND n.telegram_id=r.recipient_id AND n.event_key='tiktok_incoming:'||r.id::text
      JOIN saas_zernio_tiktok_messages m ON
        (m.tenant_id,m.source_id,m.account_id,m.conversation_id,m.platform_message_id)
        =(r.tenant_id,r.source_id,r.account_id,r.conversation_id,r.message_id)
      WHERE (r.tenant_id,r.source_id,r.account_id,r.incarnation)=(%s::uuid,%s::uuid,%s,%s::uuid)
        AND r.id=%s::uuid AND r.recipient_id=%s AND b.state='active' AND m.direction='incoming'
        AND {_STAFF_MESSAGE_PROOF}""", (*scope, incarnation, notification_id, actor))
    row = cur.fetchone()
    if not row:
        raise TenantLinearError('notification_unavailable', 404)
    thread = row['conversation_id']
    return {'provider':'tiktok', 'zernio':True, 'channel_id':scope[1], 'conversation_id':thread,
            'source_revision':_rev(scope,incarnation,thread)}
