"""Authoritative evidence for a repeated sales contact on the website widget."""
from datetime import timedelta
from hashlib import sha256
import json

from tenant_ai_follow_up_store import _datetime
from tenant_ai_tool_source import widget_origin
from tenant_linear_policy import TenantLinearError
from tenant_sales_follow_up_source import completion
from tenant_sales_risk_evidence import unmet_contact

GRACE = timedelta(minutes=10)


def read(cur, profile, route, task_id, *, activated_at):
    """Return redacted evidence only for a previously handled, assigned sales task.

    Reuse the worker's exact first completion and current widget authorization.
    A stale snapshot, incomplete sync or missing first-seen proof is not absence
    of a reply. The caller must re-run this check under current owner/task ACL
    before displaying a notification.
    """
    if route.get('provider') != 'operator_widget':
        return None
    tenant, actor = profile['tenant_id'], profile['telegram_id']
    try:
        origin = widget_origin(cur, tenant, actor, route, write=True)
        handled = completion(cur, profile, route, task_id)
    except TenantLinearError as error:
        if error.status >= 500:
            raise
        return None
    args = (tenant, route['channel_id'], route['lead_id'], route['conversation_id'])
    cur.execute("""SELECT d.latest_in,d.revision,s.generation,now() AS checked
      FROM saas_widget_dialogs d JOIN saas_widget_sources s USING (tenant_id,instance)
      WHERE (d.tenant_id,d.instance,d.chat_id,d.identity)=(%s,%s,%s,%s)
        AND d.visible AND d.state='accepted' AND d.operator_id=%s AND d.upstream_status='open'
        AND d.before_id IS NULL AND d.active_snapshot IS NULL AND d.fetched_at=d.upstream_at
        AND d.high_id=d.latest_in
        AND d.checked_at BETWEEN now()-interval '90 seconds' AND now()
        AND s.refreshed_at BETWEEN now()-interval '90 seconds' AND now()
      FOR SHARE OF d,s""", (*args, actor))
    head = cur.fetchone()
    if not head:
        return None
    cur.execute("""SELECT mid,sender,at,first_seen_at,first_seen_generation,first_seen_revision
      FROM saas_widget_messages WHERE (tenant_id,instance,chat_id,identity)=(%s,%s,%s,%s)
        AND sender IN ('client','operator') ORDER BY mid DESC LIMIT 2 FOR SHARE""", args)
    messages = cur.fetchall()
    if len(messages)!=2 or messages[0]['mid']!=head['latest_in']:
        return None
    checked = _datetime(head['checked'])
    after = max(handled['at'], activated_at)
    for row in messages:
        if (row['sender']!='client' or row['first_seen_generation']!=head['generation']
                or row['first_seen_revision']!=head['revision'] or not row['first_seen_at']
                or not after < _datetime(row['at']) <= _datetime(row['first_seen_at']) <= checked):
            return None
    newest, older = messages
    if (_datetime(newest['first_seen_at']) + GRACE > checked
            or _datetime(newest['at']) < _datetime(older['at'])):
        return None
    # Suppress an open or previously acted-on obligation on this exact route.
    # Missing generation on an otherwise matching native task is ambiguous,
    # so it suppresses the signal rather than making a false missing-task claim.
    cur.execute("""SELECT 1 FROM saas_crm_native_tasks n
      WHERE n.tenant_id=%s AND n.id<>%s::uuid AND n.origin @> %s::jsonb
        AND (NOT (n.origin ? 'source_revision') OR n.origin->>'source_revision'=%s)
        AND ((n.status='open' AND n.archived_at IS NULL)
             OR n.updated_at>=%s) LIMIT 1""",
      (tenant, task_id, json.dumps({key:origin[key] for key in (
          'kind','provider','channel_id','lead_id','conversation_id')}),
       origin['source_revision'], handled['at']))
    if cur.fetchone():
        return None
    scope = sha256(json.dumps([route['channel_id'], route['lead_id'],
        route['conversation_id'], origin['source_revision']], separators=(',', ':')).encode()).hexdigest()
    return unmet_contact(tenant, {
        'kind':'repeat_inbound_unhandled','tenant_id':tenant,
        'proof_complete':True,'not_handled':True,'scope_key':scope,
        'message_id':str(newest['mid']),'message_at':_datetime(newest['at']),
        'checked_through':checked
    },started_at=activated_at,checked_at=checked,grace=GRACE)
