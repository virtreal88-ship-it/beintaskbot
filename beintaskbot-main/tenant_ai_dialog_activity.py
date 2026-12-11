"""Staff-only, exact-route projection of completed AI operations and AI stops.

Call only after ordinary CRM history has independently authorized the route.
The provider payload, outbound history, unread counters and system state are
not mutated by reads. No prompts, employee IDs or object details are exposed.
"""
import hashlib
import json
import logging
from datetime import datetime, timezone
from uuid import uuid4

import psycopg

TOOLS = {
    'task.create':'ai_task_created', 'task.assign':'ai_task_assigned',
    'task.set_status':'ai_task_status_changed', 'case.create':'ai_case_created',
    'case.assign':'ai_case_assigned', 'deal.create':'ai_deal_created',
    'deal.assign':'ai_deal_assigned', 'deal.move':'ai_deal_moved',
    'contact.create':'ai_contact_created', 'company.create':'ai_company_created',
    'dialog.comment':'ai_comment_added', 'customer.save_phone':'ai_phone_saved',
    'dialog.transfer':'ai_dialog_transferred',
}
LEGACY_CONNECT = {
    'native_create_task':'ai_task_created','native_move_stage':'ai_deal_moved',
    'native_assign_responsible':'ai_deal_assigned','native_find_create_deal':'ai_deal_created',
}
TRANSITIONS = {'ai_agent_paused','ai_agent_handoff','ai_agent_resumed'}
LIMIT = 40
logger = logging.getLogger(__name__)


def _key(provider,channel,conversation,revision):
    return hashlib.sha256(json.dumps([provider,str(channel),conversation,revision],
                                      separators=(',',':')).encode()).hexdigest()


def record(cur,tenant,provider,channel,conversation,kind,*,revision=None,actor=None):
    """Persist only real transitions using the existing audit journal."""
    if kind not in {*TRANSITIONS,*LEGACY_CONNECT.values()} or provider not in ('connect','instagram'):
        return
    if provider=='instagram' and not revision:
        return
    cur.execute('SAVEPOINT ai_dialog_activity_write')
    try:
        cur.execute("""INSERT INTO saas_tenant_audit_events
          (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
          VALUES(%s,%s::uuid,%s,%s,'ai_dialog_activity',%s,'{}')""",
          (uuid4(),tenant,actor,kind,_key(provider,channel,conversation,revision)))
    except psycopg.Error:
        cur.execute('ROLLBACK TO SAVEPOINT ai_dialog_activity_write')
        logger.warning('Optional AI dialog activity audit could not be written')
    finally:
        cur.execute('RELEASE SAVEPOINT ai_dialog_activity_write')


def widget_revision(generation,lead,conversation):
    return hashlib.sha256(f'{generation}:{lead}:{conversation}'.encode()).hexdigest()


def _stamp(value):
    if isinstance(value,str):
        value=datetime.fromisoformat(value.replace('Z','+00:00'))
    return value.astimezone(timezone.utc).isoformat()


def _projection(cur,tenant,provider,channel,conversation,revision,since):
    cur.execute("SELECT to_regclass('saas_ai_tool_operations') IS NOT NULL AS ready")
    rows=[]
    if cur.fetchone()['ready']:
        cur.execute("""SELECT id::text AS id,tool_id,resolved_at AS at
              FROM saas_ai_tool_operations WHERE tenant_id=%s::uuid AND state='applied'
                AND resolved_at IS NOT NULL AND (%s::timestamptz IS NULL OR created_at>=%s::timestamptz)
                AND context->>'provider'=%s
                AND context->>'channel_id'=%s AND context->>'conversation_id'=%s
                AND tool_id=ANY(%s::text[]) AND (%s::text IS NULL OR
                  (CASE WHEN context->>'provider'='tiktok' THEN
                     COALESCE(context->>'activity_source_revision',split_part(context->>'ai_revision',':',1))
                   ELSE COALESCE(context->>'activity_source_revision',context->>'source_revision') END)=%s)
              ORDER BY resolved_at DESC,id DESC LIMIT %s""",
              (tenant,since,since,provider,str(channel),conversation,list(TOOLS),revision,revision,LIMIT))
        rows=[{'id':'ai-tool:'+row['id'],'kind':TOOLS[row['tool_id']],'at':_stamp(row['at'])}
              for row in cur.fetchall()]
    if provider in ('connect','instagram'):
        cur.execute("""SELECT id::text AS id,action,created_at AS at FROM saas_tenant_audit_events
            WHERE tenant_id=%s::uuid AND entity_type='ai_dialog_activity' AND entity_id=%s
              AND action=ANY(%s::text[]) AND (%s::timestamptz IS NULL OR created_at>=%s::timestamptz)
              ORDER BY created_at DESC,id DESC LIMIT %s""",
            (tenant,_key(provider,channel,conversation,revision),sorted({*TRANSITIONS,*LEGACY_CONNECT.values()}),since,since,LIMIT))
        rows += [{'id':'ai-transition:'+row['id'],'kind':row['action'],'at':_stamp(row['at'])}
                 for row in cur.fetchall()]
    return sorted({r['id']:r for r in rows}.values(),key=lambda item:(item['at'],item['id']))[-LIMIT:]


def page(cur,tenant,provider,channel,conversation,*,revision=None,since=None):
    """Keep the existing history response available if this optional projection fails."""
    if provider not in ('connect','instagram','tiktok','operator_widget') or not channel or not conversation:
        return {}
    if provider!='connect' and not revision:
        return {}
    cur.execute('SAVEPOINT ai_dialog_activity_read')
    try:
        events=_projection(cur,tenant,provider,channel,conversation,revision,since)
    except psycopg.Error:
        cur.execute('ROLLBACK TO SAVEPOINT ai_dialog_activity_read')
        return {}  # Missing data is not an empty authoritative result.
    finally:
        cur.execute('RELEASE SAVEPOINT ai_dialog_activity_read')
    return {'ai_activity_events':events}


def tiktok_page(cur,tenant,channel,conversation,incarnation,message_ids):
    """Read only confirmed AI operations sourced from signed messages in this live incarnation."""
    ids=list(dict.fromkeys(value for value in message_ids if isinstance(value,str) and value))[:100]
    if not ids:
        return {'ai_activity_events':[]}
    cur.execute("SELECT to_regclass('saas_ai_tool_operations') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return {}
    from tenant_zernio_dialog_read import _STAFF_MESSAGE_PROOF
    cur.execute("SAVEPOINT tiktok_ai_activity_read")
    try:
        cur.execute(f"""SELECT o.id::text AS id,o.tool_id,o.resolved_at AS at
            FROM saas_ai_tool_operations o
            WHERE o.tenant_id=%s::uuid AND o.state='applied' AND o.resolved_at IS NOT NULL
              AND o.context->>'provider'='tiktok' AND o.context->>'channel_id'=%s
              AND o.context->>'conversation_id'=%s AND o.tool_id=ANY(%s::text[])
              AND COALESCE(o.context->'source'->>'external',o.context->'source'->>'id')=ANY(%s::text[])
              AND EXISTS (SELECT 1 FROM saas_zernio_tiktok_messages m
                JOIN saas_zernio_tiktok_bindings b
                  ON (b.tenant_id,b.source_id,b.account_id)=(m.tenant_id,m.source_id,m.account_id)
                WHERE m.tenant_id=o.tenant_id AND m.source_id=%s::uuid
                  AND m.conversation_id=o.context->>'conversation_id'
                  AND b.incarnation=%s::uuid AND b.state='active'
                  AND o.created_at>=b.activated_at
                  AND m.platform_message_id=ANY(%s::text[]) AND {_STAFF_MESSAGE_PROOF})
            ORDER BY o.resolved_at,o.id LIMIT %s""",
            (tenant,str(channel),conversation,list(TOOLS),ids,str(channel),incarnation,ids,LIMIT))
        rows=cur.fetchall()
    except psycopg.Error:
        cur.execute('ROLLBACK TO SAVEPOINT tiktok_ai_activity_read')
        return {}
    finally:
        cur.execute('RELEASE SAVEPOINT tiktok_ai_activity_read')
    return {'ai_activity_events':[{'id':'ai-tool:'+row['id'],'kind':TOOLS[row['tool_id']],
                                   'at':_stamp(row['at'])} for row in rows]}
