"""Staged Zernio staff policy. Not wired to HTTP or to sending.

Provide the configured Receiver from trusted server settings, not the body.
Keep the principal, exact work check and subsequent query/mutation in one
short transaction. No Gateway environment or identity fallback is used.
"""
from dataclasses import dataclass
from uuid import UUID

from tenant_linear_policy import TenantLinearError
from tenant_policy import TenantPolicy
from tenant_scoped_access import ACTIVE_TENANT_STATUSES, allows_owned_resource, profile_actor
from tenant_scoped_access_store import read_access_profile
from tenant_tiktok_source import policy_key
from tenant_zernio_dialog_read import _id, _rev
from tenant_zernio_direct_work import KEY, TABLE, _get
from tenant_zernio_webhook import Receiver


def _deny():
    raise TenantLinearError("dialog_unavailable", 404)


def _uuid(value):
    try:
        result = UUID(str(value))
        if result.int:
            return str(result)
    except (TypeError, ValueError):
        pass
    _deny()


def _member_id(value):
    raw = str(value)
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 19:
        return None
    val = int(raw)
    return val if 0 < val < 2**63 else None


def _scope(policy, action):
    action_scope = policy.action_scope("dialogs", action)
    if action_scope is not None:
        return action_scope
    # A legacy module/action grant plus exact roster membership permits the
    # employee's own claim, not reading colleagues' private conversations.
    return "self" if policy.legacy_allows_action("dialogs", action) else "none"


def _roster(row):
    value = row.get("value") if row else None
    ids = value.get("employee_ids") if isinstance(value, dict) else None
    if not isinstance(ids, list) or any(type(item) is not int or not 0 < item < 2**63 for item in ids):
        return frozenset()
    return frozenset(ids)


@dataclass(frozen=True)
class Principal:
    """Internal authorization snapshot; never serialize to the client."""
    tenant: str
    source: str
    account: str
    incarnation: str
    actor: int
    department: str | None
    view_scope: str
    update_scope: str
    owner: bool
    roster: frozenset[int]

    @property
    def route(self):
        return self.tenant, self.source, self.account, self.incarnation

    def revision(self, thread):
        return _rev(self.route[:3], self.incarnation, _id(thread))


def principal(cur, authenticated, source, account, incarnation, *, receiver):
    """Authorize exact current source. No request role, grants or roster trusted."""
    if type(receiver) is not Receiver or not isinstance(authenticated, dict):
        _deny()
    tenant = _uuid(authenticated.get("tenant_id"))
    source = _uuid(source)
    incarnation = _uuid(incarnation)
    actor = _member_id(authenticated.get("telegram_id"))
    if not actor or (tenant, source, incarnation, account) != (*receiver.scope, receiver.account_id):
        _deny()

    # Same lock order as roster writer: source policy before employee rows.
    cur.execute("""SELECT value FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s::uuid AND policy_key=%s FOR SHARE""", (tenant, policy_key(source)))
    roster = _roster(cur.fetchone())
    current = read_access_profile(cur, tenant, actor, lock=True)
    if (not current or current.get("active") is not True
            or str(current.get("tenant_id")) != tenant
            or _member_id(current.get("telegram_id")) != actor
            or current.get("tenant_status") not in ACTIVE_TENANT_STATUSES
            or current.get("role") == "master"):
        _deny()
    owner = current.get("role") == "owner"
    if owner and _member_id(current.get("company_owner_id")) != actor:
        _deny()
    policy = TenantPolicy(current)
    department = str(current["department_id"]) if current.get("department_id") else None
    view, update = ("all", "all") if owner else (_scope(policy, "view"), _scope(policy, "update"))
    if not owner and (actor not in roster or view == "none" or view == "department" and not department):
        _deny()

    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_bindings
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s
          AND incarnation=%s::uuid AND state='active' FOR SHARE""", (tenant, source, _id(account), incarnation))
    if not cur.fetchone():
        _deny()
    return Principal(tenant, source, account, incarnation, actor, department, view, update, owner, roster)


def _can_view(cur, subject, row):
    if subject.owner:
        return True
    if not row:
        return False  # Don't grant staff access to history lacking current-generation work proof.
    state, claimant = row["state"], row["operator_id"]
    if state == "waiting":
        return claimant is None  # A genuine unclaimed arrival for this assigned source.
    if state=="closed" and claimant is None:
        return subject.view_scope=="all"
    if state not in {"accepted", "closed"} or not claimant:
        return False
    if subject.view_scope == "all":
        return True
    if subject.view_scope == "self":
        return claimant == subject.actor
    if subject.view_scope != "department" or claimant not in subject.roster:
        return False
    cur.execute("""SELECT department_id FROM saas_tenant_members
        WHERE tenant_id=%s::uuid AND telegram_id=%s AND active FOR SHARE""", (subject.tenant, claimant))
    member = cur.fetchone()
    actor = profile_actor({"tenant_id": subject.tenant, "telegram_id": subject.actor,
                           "department_id": subject.department, "active": True})
    return allows_owned_resource(actor, {"tenant_id": subject.tenant, "responsible_member_id": claimant,
                                         "responsible_department_id": member.get("department_id") if member else None},
                                 subject.view_scope)


STAFF_WORK_FLAG = "ZERNIO_TIKTOK_STAFF_WORK_ENABLED"


def work_enabled(env):
    return (env.get(STAFF_WORK_FLAG) == "1"
            and env.get("ZERNIO_TIKTOK_STAFF_READ_ENABLED") == "1")


def _writable(subject):
    return (subject.update_scope != "none"
            and (subject.update_scope != "department" or bool(subject.department)))


def work_payload(subject, row, *, reopen=False):
    """Expose only a current action and revision, never another employee's ID."""
    if not row or not _writable(subject):
        return {"work_actions": []}
    eligible = ("accept" if row["state"] == "waiting" and row["operator_id"] is None else
                "close" if row["state"] == "accepted" and row["operator_id"] == subject.actor else
                "start" if reopen and row["state"] == "closed" and row["operator_id"] == subject.actor else None)
    if eligible is None:
        return {"work_actions": []}
    return {"work_actions": [eligible], "work": {"state": row["state"], "revision": row["revision"]}}


def apply_work(cur, subject, thread, *, expected_revision, action, expected_work_revision, reopen=None):
    """Apply staff claim/close under the same locks as the current roster and work proof."""
    if action not in ("accept", "close") and not (action=="start" and callable(reopen)):
        _deny()
    row = route_work(cur, subject, thread, expected_revision=expected_revision,
                     action=action, expected_work_revision=expected_work_revision, reopen=reopen)
    target = "closed" if action == "close" else "accepted"
    cur.execute(f"""UPDATE {TABLE} SET state=%s, operator_id=%s,
        ended_at=CASE WHEN %s THEN clock_timestamp() ELSE NULL END, revision=revision+1
        WHERE {KEY} AND revision=%s RETURNING state,operator_id,revision""",
        (target, subject.actor, action == "close", *subject.route, _id(thread), row["revision"]))
    changed = cur.fetchone()
    if not changed:
        raise TenantLinearError("work_revision_changed", 409)
    from tenant_zernio_direct_work import _record_event
    _record_event(cur,(*subject.route,_id(thread)),subject.actor,action)
    return {"work": {"state": changed["state"], "revision": changed["revision"]},
            "work_state": changed["state"], "work_actions": work_payload(subject, changed)["work_actions"]}


def route_work(cur, subject, thread, *, expected_revision, action=None, expected_work_revision=None, reopen=None):
    """Read a current-generation work row, or lock one for accept/close.

    A mutation must supply both revisions and hold the lock until completion.
    This grants no sending, transfer, comments, CRM links, AI or
    provider access. For staff lists, apply these semantics before pagination
    using a real SQL projection; don't load broad history and filter afterward.
    """
    if type(subject) is not Principal or action not in (None,"accept","close","start"):
        _deny()
    thread = _id(thread)
    if expected_revision != subject.revision(thread):
        _deny()
    row = _get(cur, (*subject.route, thread), lock=action is not None)
    if not _can_view(cur, subject, row):
        _deny()
    if action is None:
        return row
    if not row or not _writable(subject):
        _deny()
    allowed = (action == "accept" and row["state"] == "waiting" and row["operator_id"] is None
               or action == "close" and row["state"] == "accepted" and row["operator_id"] == subject.actor
               or action == "start" and row["state"] == "closed" and row["operator_id"] == subject.actor
                  and callable(reopen) and reopen(cur,subject,thread,row) is True)
    if not allowed:
        _deny()
    if type(expected_work_revision) is not int or not 0 < expected_work_revision < 2**63:
        raise TenantLinearError("invalid_work_revision", 400)
    if row["revision"] != expected_work_revision:
        raise TenantLinearError("work_revision_changed", 409)
    return row


def reply_claim(cur, subject, thread, *, expected_revision, expected_work_revision):
    """Locked CRM claim only. Provider eligibility and outbox fence are separate."""
    if type(subject) is not Principal or not _writable(subject):
        _deny()
    thread = _id(thread)
    if expected_revision != subject.revision(thread):
        _deny()
    row = _get(cur, (*subject.route, thread), lock=True)
    if not row or row["state"] != "accepted" or row["operator_id"] != subject.actor:
        _deny()
    if type(expected_work_revision) is not int or not 0 < expected_work_revision < 2**63:
        raise TenantLinearError("invalid_work_revision", 400)
    if expected_work_revision != row["revision"]:
        raise TenantLinearError("work_revision_changed", 409)
    return row


def list_visibility(subject):
    """SQL on the internal work alias 'w'; never load broad rows then filter.

    This is the list analogue of _can_view. Each query is a DB snapshot under
    the held source/actor/policy locks; detail separately locks exact work.
    """
    waiting = "(w.state='waiting' AND w.operator_id IS NULL)"
    claimed = "(w.state IN ('accepted','closed') AND w.operator_id IS NOT NULL)"
    if subject.view_scope == "all":
        return f"({waiting} OR {claimed} OR (w.state='closed' AND w.operator_id IS NULL))", ()
    if subject.view_scope == "self":
        return f"({waiting} OR ({claimed} AND w.operator_id=%s))", (subject.actor,)
    if subject.view_scope == "department" and subject.department:
        return f"""({waiting} OR ({claimed} AND w.operator_id=ANY(%s::bigint[])
            AND EXISTS(SELECT 1 FROM saas_tenant_members m
                       WHERE m.tenant_id=w.tenant_id AND m.telegram_id=w.operator_id
                         AND m.active AND m.department_id=%s::uuid)))""", (
            sorted(subject.roster), subject.department)
    return "FALSE", ()
