"""Scoped edits to a verified retained Kommo task, without provider I/O."""
import asyncio
from datetime import datetime, timezone
import re
from uuid import uuid4

from aiohttp import web
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest, require, revisions
from tenant_kommo_local_state import audit, enabled, write
from tenant_policy import TenantPolicy, positive_id
from tenant_task_flow import TaskFlowError, _attempt, _positive, _rows, query


PRIORITIES = {"low", "normal", "high", "urgent"}


def normalize(body):
    if not isinstance(body, dict) or set(body) not in ({"task_id", "expected_revision", "due_at"},
                                                        {"task_id", "expected_revision", "text", "due_at", "priority"}):
        raise TaskFlowError("board_invalid_request")
    ident = body["task_id"]
    due_only = "text" not in body
    revision, text, due, priority = body["expected_revision"], body.get("text"), body["due_at"], body.get("priority")
    if (not isinstance(ident, str) or not isinstance(revision, str) or not re.fullmatch("[a-f0-9]{64}", revision)
            or not due_only and (not isinstance(text, str) or not text.strip() or len(text) > 3500 or "\x00" in text)
            or priority is not None and (not isinstance(priority, str) or priority not in PRIORITIES)):
        raise TaskFlowError("board_invalid_request")
    if due is not None:
        try:
            if not isinstance(due, str):
                raise ValueError
            parsed = datetime.fromisoformat(due.replace("Z", "+00:00"))
            if parsed.tzinfo is None or not 1970 <= parsed.year < 2100:
                raise ValueError
            due = parsed.astimezone(timezone.utc).isoformat()
        except (ValueError, OverflowError):
            raise TaskFlowError("board_invalid_deadline") from None
    return _positive(ident), revision, ({"due_at": due} if due_only else dict(text=text.strip(), due_at=due, priority=priority))


def _ready(cur):
    cur.execute("""SELECT to_regclass('saas_crm_board_provenance') IS NOT NULL
      AND to_regclass('saas_crm_kommo_local_state') IS NOT NULL AS available""")
    return bool(cur.fetchone()["available"])


def _task_scope(policy, action, tenant):
    # Legacy imported provider fields are not evidence of CRM self/department
    # ownership; those narrower scopes must not be interpreted as tenant-wide.
    return policy.action_scope("tasks", action) in (None, "all") and policy.allows_resource(
        "tasks", action, {"tenant_id": tenant}
    )


def _writable(cur, profile, row, binding):
    policy = TenantPolicy(profile)
    tenant = binding.tenant_id
    if not _task_scope(policy, "update", tenant):
        return False
    if policy.privileged:
        return True  # _rows still excludes archived deals and enforces template ACL.
    scope = policy.kommo_task_scope()
    raw = row.get("raw") or {}
    if (scope.get("marker") and scope["marker"] in str(raw.get("text") or "")
            or scope.get("kommo_user_id") and positive_id(raw.get("created_by")) == scope["kommo_user_id"]):
        return True
    # Legacy pipeline visibility is not itself proof that a matching lead ID
    # belongs to this task's historical account/generation.
    lead = row.get("kommo_lead_id")
    if not lead:
        return False
    cur.execute("""SELECT tenant_id,pipeline_id,status_id,raw FROM saas_crm_deals
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL""", (tenant, int(lead)))
    deal = cur.fetchone()
    return bool(deal and isinstance(deal["raw"], dict) and deal["raw"].get("source") != "connect"
                and policy.can_access_kommo_deal(deal)
                and revisions(cur, tenant, "leads", [lead], binding, {str(lead): deal["raw"]}))


def lookup(cur, profile, rows, *, known_offline=False, detail=False):
    """Read overlays in one bounded query after the existing task ACL filter."""
    tenant = str(profile["tenant_id"])
    if (not rows or not enabled(tenant) or not _task_scope(TenantPolicy(profile), "view", tenant)
            or not _ready(cur) or (not known_offline and kommo_connected(cur, tenant))):
        return {}
    cur.execute("""SELECT p.external_id,p.account_id,p.connection_generation,p.raw_digest,p.source_revision,s.value
      FROM saas_crm_board_provenance p
      LEFT JOIN saas_crm_kommo_local_state s
        ON (s.tenant_id,s.resource,s.external_id,s.account_id,s.connection_generation)
         = (p.tenant_id,p.resource,p.external_id,p.account_id,p.connection_generation)
      WHERE p.tenant_id=%s::uuid AND p.resource='tasks' AND p.external_id=ANY(%s::bigint[])""",
        (tenant, [int(row["kommo_task_id"]) for row in rows]))
    proofs = {str(item["external_id"]): item for item in cur.fetchall()}
    result = {}
    for row in rows:
        ident = str(row["kommo_task_id"])
        p = proofs.get(ident)
        if not p or not isinstance(row.get("raw"), dict) or p["raw_digest"] != digest(row["raw"]):
            continue
        try:
            binding = ProviderBinding(tenant, "kommo", p["account_id"], p["connection_generation"])
        except ValueError:
            continue
        if p["source_revision"] != digest({
            "binding": vars(binding), "resource": "tasks", "id": ident, "raw": p["raw_digest"],
        }):
            continue
        overlay = p["value"] or {}
        if not isinstance(overlay, dict):
            continue
        allow = (detail and not (row["completed"] or row["raw"].get("is_completed") is True or overlay.get("completed"))
                 and _writable(cur, profile, row, binding))
        result[ident] = (binding, p["source_revision"], overlay, allow)
    return result


def _version(proof, overlay):
    return digest([proof, overlay.get("offline_task_fields_revision"), bool(overlay.get("completed"))])


def project(row, info):
    _, proof, overlay, allowed = info
    changes = overlay.get("offline_task_fields")
    if isinstance(overlay.get("text"), str):
        row["text"] = row["description"] = overlay["text"]
    if isinstance(changes, dict):
        row.update({k: changes[k] for k in ("due_at", "priority", "text") if k in changes})
        row["description"] = row["text"]
    if allowed and row["status"] == "open":
        row["offline_edit_revision"] = _version(proof, overlay)


def update(profile, body):
    stage=None
    if isinstance(body,dict) and 'linked_deal_stage' in body:
        from tenant_task_deal_stage import normalize as normalize_stage
        try:
            stage=normalize_stage(body['linked_deal_stage'])
        except (ValueError,TypeError):
            raise TaskFlowError('board_invalid_request') from None
        body={k:v for k,v in body.items() if k!='linked_deal_stage'}
    ident, expected, proposed = normalize(body)
    # Lock the binding fence even when the legacy scope flag is off.
    def operation(cur, member, _profiles):
        tenant = str(member["tenant_id"])
        if current_binding(cur, tenant, lock=False) or kommo_connected(cur, tenant) or not enabled(tenant):
            raise TaskFlowError("board_source_sync_required", 409)
        cur.execute("""SELECT raw FROM saas_crm_tasks
          WHERE tenant_id=%s::uuid AND kommo_task_id=%s FOR UPDATE""", (tenant, int(ident)))
        cached = cur.fetchone()
        if not cached:
            raise TaskFlowError("task_forbidden", 403)
        rows = _rows(cur, member, "kommo", task_id=ident)
        if not rows:
            raise TaskFlowError("task_forbidden", 403)
        row = rows[0]
        if row["status"] != "open":
            raise TaskFlowError("board_task_completed", 409)
        revision = row.get("offline_edit_revision")
        if not revision:
            raise TaskFlowError("task_forbidden", 403)
        if revision != expected:
            raise TaskFlowError("board_conflict", 409)
        info = lookup(cur, member, [{**row, "raw": cached["raw"]}], known_offline=True, detail=True)
        if ident not in info:
            raise TaskFlowError("board_source_sync_required", 409)
        binding, proof, overlay, allowed = info[ident]
        if overlay.get("completed"):
            raise TaskFlowError("board_task_completed", 409)
        require(cur, binding, "tasks", ident, proof)
        if not allowed or _version(proof, overlay) != expected:
            raise TaskFlowError("board_conflict", 409)
        before = {key: row.get(key) for key in proposed}
        if before["due_at"]:
            before["due_at"] = datetime.fromisoformat(before["due_at"]).astimezone(timezone.utc).isoformat()
        if "priority" in before and before["priority"] not in PRIORITIES:
            before["priority"] = None
        changed = [key for key in proposed if proposed[key] != before[key]]
        if changed:
            previous = overlay.get("offline_task_fields")
            fields = {**(previous if isinstance(previous, dict) else {}), **proposed}
            write(cur, binding, "tasks", int(ident), {
                **overlay, "offline_task_fields": fields, "offline_task_fields_revision": str(uuid4()),
            })
            audit(cur, binding, int(member["telegram_id"]), "kommo_task_offline_edit", "kommo_task", int(ident),
                  {"fields": changed, "connection_generation": binding.connection_generation})
            row = _rows(cur, member, "kommo", task_id=ident)[0]
        if stage:
            from tenant_task_deal_stage import apply_retained
            moved=apply_retained(cur,member,ident,binding,cached['raw'],stage)
            row={**row,'deal_stage_change':moved}
        return {"local_only": True, "task": row}

    return _attempt(profile, operation, lock_binding=True)


def handler(*, member, origin, logger, action=update):
    async def route(request):
        headers = {"Cache-Control": "no-store"}
        try:
            profile = member(request)
            if not profile or request.content_type != "application/json" or request.headers.get("Origin", "").rstrip("/") != origin.rstrip("/"):
                raise TaskFlowError("task_forbidden", 403)
            query(request, profile, required=True)
            try:
                body = await request.json()
            except ValueError:
                raise TaskFlowError("board_invalid_request") from None
            result = await asyncio.to_thread(action, profile, body)
            return web.json_response({"success": True, **result}, headers=headers)
        except TaskFlowError as error:
            return web.json_response({"success": False, "error": error.code, "code": error.code}, status=error.status, headers=headers)
        except Exception:
            logger.exception("CRM-only retained Kommo task edit failed")
            return web.json_response({"success": False, "error": "task_unavailable", "code": "task_unavailable"}, status=503, headers=headers)
    return route
