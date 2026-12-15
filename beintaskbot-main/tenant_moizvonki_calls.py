"""Internal call-event core for Мои Звонки. No public ingress or audio route.

The eventual authenticated adapter owns provider field mapping, tenant/connection
resolution and access policy. Never pass an unverified webhook body to this store.
Callers own the PostgreSQL transaction; cursors use dict rows.
"""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import re
from uuid import UUID, uuid4


class CallEventError(ValueError):
    pass


_ID = re.compile(r"[A-Za-z0-9_:@.-]{1,128}\Z")
_PHONE = re.compile(r"[+0-9() .-]{1,48}\Z")
_DIRECTIONS = {"incoming", "outgoing"}
_STATUSES = {"unknown", "answered", "missed"}


def _key(value):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise CallEventError("invalid_event_id")
    return value


def _uuid(value):
    try:
        result = UUID(str(value))
    except (TypeError, AttributeError, ValueError):
        raise CallEventError("invalid_scope_id") from None
    if result.int == 0:
        raise CallEventError("invalid_scope_id")
    return str(result)


def normalize_phone(value, *, azerbaijan=False):
    """Use the configured region for local numbers; never guess by a suffix."""
    if not isinstance(value, str) or not _PHONE.fullmatch(value.strip()):
        raise CallEventError("invalid_phone")
    compact = re.sub(r"[() .-]", "", value.strip())
    if compact.startswith("+"):
        digits = compact[1:]
    elif compact.startswith("00"):
        digits = compact[2:]
    elif azerbaijan and re.fullmatch(r"0[1-9][0-9]{8}", compact):
        digits = "994" + compact[1:]
    elif azerbaijan and re.fullmatch(r"994[1-9][0-9]{8}", compact):
        digits = compact
    else:
        raise CallEventError("invalid_phone")
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise CallEventError("invalid_phone")
    if digits.startswith("994") and not re.fullmatch(r"994[1-9][0-9]{8}", digits):
        raise CallEventError("invalid_phone")
    return "+" + digits


def _instant(value):
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise CallEventError("call_time_requires_timezone")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class CallEvent:
    external_id: str
    customer_phone: str
    occurred_at: datetime
    direction: str
    status: str
    duration_seconds: int | None = None
    employee_ref: str | None = None
    recording_available: bool = False
    customer_name: str | None = field(default=None, compare=False)

    def __post_init__(self):
        _key(self.external_id)
        if normalize_phone(self.customer_phone) != self.customer_phone:
            raise CallEventError("phone_must_be_canonical")
        object.__setattr__(self, "occurred_at", _instant(self.occurred_at))
        if self.direction not in _DIRECTIONS or self.status not in _STATUSES:
            raise CallEventError("invalid_call_state")
        if self.duration_seconds is not None and (
            type(self.duration_seconds) is not int or not 0 <= self.duration_seconds <= 86400
        ):
            raise CallEventError("invalid_call_duration")
        if self.employee_ref is not None:
            _key(self.employee_ref)
        if self.customer_name is not None:
            if not isinstance(self.customer_name, str) or not 0<len(self.customer_name)<=180 or not self.customer_name.isprintable():
                raise CallEventError("invalid_customer_name")
        if type(self.recording_available) is not bool:
            raise CallEventError("invalid_recording_state")
        if self.status == "missed" and self.recording_available:
            raise CallEventError("missed_call_has_recording")


def merge_event(previous, incoming):
    """Apply non-destructive enrichment; ambiguous core facts fail closed."""
    if any(getattr(previous, field) != getattr(incoming, field) for field in (
        "external_id", "customer_phone", "occurred_at", "direction"
    )):
        raise CallEventError("call_identity_conflict")
    if (previous.status != incoming.status
        and previous.status != "unknown" and incoming.status != "unknown"):
        raise CallEventError("call_status_conflict")

    def enrich(field):
        old, new = getattr(previous, field), getattr(incoming, field)
        if old is not None and new is not None and old != new:
            raise CallEventError("call_metadata_conflict")
        return old if old is not None else new

    return replace(
        previous,
        status=incoming.status if previous.status == "unknown" else previous.status,
        duration_seconds=enrich("duration_seconds"),
        employee_ref=enrich("employee_ref"),
        recording_available=previous.recording_available or incoming.recording_available,
    )


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_moizvonki_calls (
        id UUID PRIMARY KEY,
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        connection_id UUID NOT NULL,
        external_id TEXT NOT NULL CHECK (length(external_id) BETWEEN 1 AND 128),
        contact_id UUID,
        customer_phone TEXT NOT NULL,
        occurred_at TIMESTAMPTZ NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('incoming', 'outgoing')),
        status TEXT NOT NULL CHECK (status IN ('unknown', 'answered', 'missed')),
        duration_seconds INTEGER CHECK (duration_seconds BETWEEN 0 AND 86400),
        employee_ref TEXT,
        recording_available BOOLEAN NOT NULL DEFAULT FALSE,
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, connection_id, external_id),
        FOREIGN KEY (tenant_id, contact_id)
            REFERENCES saas_crm_native_contacts(tenant_id, id)
            ON DELETE SET NULL (contact_id)
    )""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_moizvonki_calls_contact_idx
        ON saas_moizvonki_calls(tenant_id, contact_id, occurred_at DESC, id DESC)
        WHERE contact_id IS NOT NULL""")


def _contact_candidates(cur, tenant, phone, *, azerbaijan):
    digits = phone[1:]
    variants = [digits, "00" + digits]
    if azerbaijan and digits.startswith("994"):
        variants.extend(("0" + digits[3:], digits[3:]))
    cur.execute("""SELECT c.id FROM saas_crm_native_contacts c
        WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL AND
          ((c.phone<>'' AND regexp_replace(c.phone,'[^0-9]','','g')=ANY(%s::text[]))
           OR EXISTS (SELECT 1 FROM saas_crm_native_contact_identities i
             WHERE (i.tenant_id,i.contact_id)=(c.tenant_id,c.id)
               AND i.identity_type='whatsapp_phone' AND i.identity_value=%s))
        ORDER BY c.id LIMIT 2 FOR SHARE OF c""", (tenant, variants, digits))
    return cur.fetchall()


def _match_contact(cur, tenant, phone, *, azerbaijan):
    rows = _contact_candidates(cur, tenant, phone, azerbaijan=azerbaijan)
    return str(rows[0]["id"]) if len(rows) == 1 else None


def _resolve_call_contact(cur, tenant, phone, *, azerbaijan, create, display_name=None):
    if not create:
        return _match_contact(cur, tenant, phone, azerbaijan=azerbaijan)
    # Use the same lock as native WhatsApp: independent deliveries for a
    # single tenant/phone must complete lookup and creation in sequence.
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                (tenant + ":wa:" + phone[1:],))
    rows = _contact_candidates(cur, tenant, phone, azerbaijan=azerbaijan)
    if rows:
        return str(rows[0]["id"]) if len(rows) == 1 else None
    contact_id = str(uuid4())
    cur.execute("""INSERT INTO saas_crm_native_contacts
        (tenant_id,id,display_name,phone) VALUES (%s::uuid,%s::uuid,%s,%s)""",
        (tenant, contact_id, display_name or phone, phone))
    return contact_id


def _event_from_row(row):
    return CallEvent(**{
        field: row[field] for field in (
            "external_id", "customer_phone", "occurred_at", "direction", "status",
            "duration_seconds", "employee_ref", "recording_available",
        )
    })


def ingest(cur, *, tenant_id, connection_id, event, azerbaijan=False, create_contact=False):
    """Persist a validated call once per connection. No raw body, URL or audio."""
    if not isinstance(event, CallEvent):
        raise CallEventError("normalized_event_required")
    tenant, connection = _uuid(tenant_id), _uuid(connection_id)
    # Resolve the customer only for a new call, never reroute an existing call
    # after a number changes owner. Serialize competing deliveries for this key.
    key = tenant, connection, event.external_id
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("moizvonki:" + ":".join(key),))
    cur.execute("""SELECT * FROM saas_moizvonki_calls
        WHERE tenant_id=%s::uuid AND connection_id=%s::uuid AND external_id=%s
        FOR UPDATE""", key)
    row = cur.fetchone()
    if row is None:
        contact = _resolve_call_contact(cur, tenant, event.customer_phone, azerbaijan=azerbaijan,
                                        create=create_contact, display_name=event.customer_name)
        call_id = str(uuid4())
        cur.execute("""INSERT INTO saas_moizvonki_calls
            (id,tenant_id,connection_id,external_id,contact_id,customer_phone,
             occurred_at,direction,status,duration_seconds,employee_ref,recording_available)
            VALUES (%s::uuid,%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,%s,%s,%s,%s)""",
            (call_id, *key, contact, event.customer_phone, event.occurred_at,
             event.direction, event.status, event.duration_seconds, event.employee_ref,
             event.recording_available))
        return {"id": call_id, "matched": contact is not None, "changed": True}

    previous = _event_from_row(row)
    merged = merge_event(previous, event)
    if merged != previous:
        cur.execute("""UPDATE saas_moizvonki_calls
            SET status=%s,duration_seconds=%s,employee_ref=%s,recording_available=%s,updated_at=now()
            WHERE tenant_id=%s::uuid AND connection_id=%s::uuid AND external_id=%s""",
            (merged.status, merged.duration_seconds, merged.employee_ref,
             merged.recording_available, *key))
    return {"id": str(row["id"]), "matched": row["contact_id"] is not None,
            "changed": merged != previous}


def contact_timeline(cur, *, tenant_id, contact_id, actor, limit=30, before=None):
    """For a verified call-enabled view: require fresh access to this contact too.

    The hosting view must also apply its call permissions and exact chat access.
    This is intentionally not called by any HTTP handler in this draft.
    """
    from tenant_crm_native_access import CRMAccessError, current_access, locked_resource

    tenant, contact = _uuid(tenant_id), _uuid(contact_id)
    if type(actor) is not int or actor <= 0:
        raise CRMAccessError()
    if type(limit) is not int or not 1 <= limit <= 100:
        raise CallEventError("invalid_timeline_limit")
    access = current_access(cur, tenant, actor, "customers", "view")
    if not access or not locked_resource(
        cur, access, "customers", "view", "saas_crm_native_contacts", tenant, contact
    ):
        raise CRMAccessError()
    args = [tenant, contact]
    seek = ""
    if before is not None:
        if not isinstance(before, (tuple, list)) or len(before) != 2:
            raise CallEventError("invalid_timeline_cursor")
        seek = "AND (occurred_at,id)<(%s,%s::uuid)"
        args.extend((_instant(before[0]), _uuid(before[1])))
    cur.execute(f"""SELECT id,occurred_at,direction,status,duration_seconds,recording_available
        FROM saas_moizvonki_calls WHERE tenant_id=%s::uuid AND contact_id=%s::uuid {seek}
        ORDER BY occurred_at DESC,id DESC LIMIT %s""", [*args, limit + 1])
    rows = cur.fetchall()
    page = [dict(row, id=str(row["id"]), source="moizvonki") for row in rows[:limit]]
    cursor = (page[-1]["occurred_at"], page[-1]["id"]) if len(rows) > limit else None
    return {"calls": page, "next_before": cursor}
