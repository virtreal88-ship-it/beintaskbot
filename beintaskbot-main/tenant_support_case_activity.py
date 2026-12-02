"""Read-only, source-scoped activity projection for a support case."""

from psycopg.errors import LockNotAvailable, QueryCanceled, UndefinedColumn, UndefinedTable


_LIMIT = 100


def _stamp(value):
    return value.isoformat() if hasattr(value, "isoformat") else value


def _message_kind(value):
    value = str(value or "").lower()
    if value in {"voice", "audio", "ptt"}:
        return "voice"
    if value in {"image", "photo", "sticker"}:
        return "photo"
    if value in {"video", "gif"}:
        return "video"
    if value in {"document", "file"}:
        return "file"
    return "text"


def project(conn, cur, tenant, ticket):
    """Build confirmed case actions without reading message bodies or calling AI.

    Case access is checked by the caller. Every source-derived row is fenced by
    tenant, the ticket's exact WhatsApp channel and conversation, and its linked
    CRM lead. Optional audit failures degrade only this projection.
    """
    ticket_id = str(ticket["id"])
    channel_id = str(ticket["channel_id"])
    conversation_id = str(ticket["conversation_id"])
    lead_id = int(ticket["lead_id"])
    events = []

    try:
        with conn.transaction():
            cur.execute("""SELECT current_setting('statement_timeout') AS previous,
                setting::integer AS milliseconds FROM pg_settings WHERE name='statement_timeout'""")
            timeout = cur.fetchone()
            budget = min(timeout["milliseconds"] or 200, 200)
            cur.execute("SELECT set_config('statement_timeout',%s,true)", (f"{budget}ms",))

            cur.execute("""SELECT COALESCE(
                (SELECT min(a.created_at) FROM saas_tenant_audit_events a
                  WHERE a.tenant_id=%s::uuid AND a.entity_type='support_ticket' AND a.entity_id=%s
                    AND a.action='support_update'
                    AND (a.payload->>'case_progress_take'='true' OR a.payload->>'status'='in_progress')),
                NULL) AS started_at""", (tenant, ticket_id))
            started_at = cur.fetchone()["started_at"]
            cur.execute('''SELECT a.id::text AS id,a.created_at,
                COALESCE(staff.display_name,'') AS actor_name
              FROM saas_tenant_audit_events a
              LEFT JOIN saas_tenant_members staff ON staff.tenant_id=a.tenant_id
                AND staff.telegram_id=a.actor_telegram_id
              WHERE a.tenant_id=%s::uuid AND a.entity_type='native_task' AND a.action='task_created'
                AND a.payload->>'case_id'=%s
              ORDER BY a.created_at DESC,a.id DESC LIMIT %s''',(tenant,ticket_id,_LIMIT+1))
            for row in cur.fetchall():
                events.append({"id":"task:"+row["id"],"kind":"task_created",
                    "at":_stamp(row["created_at"]),"actor_name":row["actor_name"]})
            if started_at is None:
                cur.execute("SELECT set_config('statement_timeout',%s,true)", (timeout["previous"],))
                return {"available": True, "events": events[:_LIMIT], "omitted": len(events)>_LIMIT}

            cur.execute("""SELECT a.id::text AS id,a.action,a.payload,a.created_at,
                COALESCE(NULLIF(m.display_name,''),'') AS actor_name
              FROM saas_tenant_audit_events a
              LEFT JOIN saas_tenant_members m ON m.tenant_id=a.tenant_id
                AND m.telegram_id=a.actor_telegram_id
              WHERE a.tenant_id=%s::uuid AND a.entity_type='support_ticket' AND a.entity_id=%s
                AND a.action IN ('support_update','support_complete') AND a.created_at>=%s
              ORDER BY a.created_at DESC,a.id DESC LIMIT %s""",
              (tenant, ticket_id, started_at, _LIMIT + 1))
            for row in cur.fetchall():
                payload = row.get("payload") or {}
                kind = "updated"
                fields = []
                if row["action"] == "support_complete" or payload.get("status") == "resolved":
                    kind = "resolved"
                elif payload.get("case_progress_take") is True:
                    kind = "taken"
                else:
                    for key in ("status", "assigned_to", "priority", "description", "next_steps", "employee_request"):
                        if key in payload:
                            fields.append(key)
                    if not fields:
                        continue
                events.append({"id": "case:" + row["id"], "kind": kind,
                    "at": _stamp(row["created_at"]), "actor_name": row["actor_name"],
                    **({"fields": fields} if fields else {}),
                    **({"status": str(payload.get("status") or "")} if kind == "updated" and "status" in payload else {})})

            cur.execute("""SELECT DISTINCT ON (m.id) a.id::text AS id,a.created_at AS accepted_at,
                COALESCE(NULLIF(staff.display_name,''),'') AS actor_name,m.message_type
              FROM saas_tenant_audit_events a
              JOIN saas_crm_messages m ON m.id::text=a.payload->>'message_id'
                AND m.tenant_id=a.tenant_id AND m.kommo_lead_id=%s AND m.channel=%s
                AND m.direction='outgoing'
                AND EXISTS (
                  SELECT 1 FROM saas_connect_conversations route
                  WHERE route.tenant_id=m.tenant_id AND route.connect_channel_id=%s::uuid
                    AND route.conversation_id=%s AND route.lead_id=m.kommo_lead_id)
              LEFT JOIN saas_tenant_members staff ON staff.tenant_id=a.tenant_id
                AND staff.telegram_id=a.actor_telegram_id
              WHERE a.tenant_id=%s::uuid AND a.action='chat_message_accepted'
                AND a.entity_type='lead' AND a.entity_id=%s AND a.actor_telegram_id IS NOT NULL
                AND a.created_at>=%s
              ORDER BY m.id,a.created_at DESC,a.id DESC LIMIT %s""",
              (lead_id, "connect:" + channel_id, channel_id, conversation_id,
               tenant, str(lead_id), started_at, _LIMIT + 1))
            for row in cur.fetchall():
                events.append({"id": "message:" + row["id"], "kind": "message_sent",
                    "message_kind": _message_kind(row["message_type"]),
                    "at": _stamp(row["accepted_at"]), "actor_name": row["actor_name"]})

            cur.execute("""SELECT count(*) AS route_count FROM (
                SELECT DISTINCT connect_channel_id,conversation_id FROM saas_connect_conversations
                WHERE tenant_id=%s::uuid AND lead_id=%s LIMIT 2
              ) routes""", (tenant, lead_id))
            task_route_is_unique = int(cur.fetchone()["route_count"] or 0) == 1
            cur.execute("""SELECT a.id::text AS id,a.created_at,
                COALESCE(NULLIF(m.display_name,''),'') AS actor_name
              FROM saas_tenant_audit_events a
              LEFT JOIN saas_tenant_members m ON m.tenant_id=a.tenant_id
                AND m.telegram_id=a.actor_telegram_id
              WHERE a.tenant_id=%s::uuid AND a.action='task_created' AND a.entity_type='kommo_task'
                AND a.actor_telegram_id IS NOT NULL AND a.created_at>=%s
                AND ((a.payload->>'support_ticket_id'=%s OR a.payload->>'case_id'=%s)
                  OR (%s AND a.payload->>'lead_id'=%s))
              ORDER BY a.created_at DESC,a.id DESC LIMIT %s""",
              (tenant, started_at, ticket_id, ticket_id, task_route_is_unique, str(lead_id), _LIMIT + 1))
            for row in cur.fetchall():
                events.append({"id": "task:" + row["id"], "kind": "task_created",
                    "at": _stamp(row["created_at"]), "actor_name": row["actor_name"]})

            cur.execute("""SELECT h.id::text AS id,h.opened_at,h.opened_by,opened.display_name AS opened_name,
                h.closed_at,h.closed_by,closed.display_name AS closed_name
              FROM saas_support_developer_chats h
              LEFT JOIN saas_tenant_members opened ON opened.tenant_id=h.tenant_id AND opened.telegram_id=h.opened_by
              LEFT JOIN saas_tenant_members closed ON closed.tenant_id=h.tenant_id AND closed.telegram_id=h.closed_by
              WHERE h.tenant_id=%s::uuid AND h.ticket_id=%s::uuid
                AND (h.opened_at>=%s OR h.closed_at>=%s)
              ORDER BY h.opened_at DESC,h.id DESC LIMIT %s""",
              (tenant, ticket_id, started_at, started_at, _LIMIT + 1))
            for row in cur.fetchall():
                if row["opened_at"] >= started_at:
                    events.append({"id": "developer-open:" + row["id"], "kind": "developer_started",
                        "at": _stamp(row["opened_at"]), "actor_name": str(row["opened_name"] or "")})
                if row["closed_at"] and row["closed_at"] >= started_at:
                    events.append({"id": "developer-close:" + row["id"], "kind": "developer_ended",
                        "at": _stamp(row["closed_at"]), "actor_name": str(row["closed_name"] or "")})

            cur.execute("SELECT set_config('statement_timeout',%s,true)", (timeout["previous"],))
    except (LockNotAvailable, QueryCanceled, UndefinedColumn, UndefinedTable):
        return {"available": False, "events": [], "omitted": False}

    events.sort(key=lambda item: (item["at"], item["id"]))
    omitted = len(events) > _LIMIT
    if omitted:
        events = events[-_LIMIT:]
    return {"available": True, "events": events, "omitted": omitted}
