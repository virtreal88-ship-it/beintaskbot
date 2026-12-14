"""Run the internal store on an in-memory PGlite / PostgreSQL engine.

Install @electric-sql/pglite in a temporary directory, then run:
PGLITE_NODE_MODULES=/tmp/moiz-test/node_modules python tests/moizvonki_pglite_smoke.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from types import ModuleType
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tenant_moizvonki_calls import CallEvent, contact_timeline, ingest, migrate
from tenant_moizvonki_provider import callback_digest, receive_finish
from tenant_moizvonki_crm import Pilot, timeline

NOW = datetime(2026, 1, 5, 8, tzinfo=timezone.utc)


def fixture(**values):
    return CallEvent(**dict({
        "external_id": "fixture-1",
        "customer_phone": "+994501234567",
        "occurred_at": NOW,
        "direction": "incoming",
        "status": "answered",
        "duration_seconds": 13,
    }, **values))


class Cursor:
    def __init__(self, child):
        self.child = child
        self.rows = []

    def execute(self, sql, params=()):
        # Match this module's psycopg %s placeholders to the PostgreSQL engine.
        count = len(sql.split("%s")) - 1
        assert count == len(params), (count, len(params))
        parts = sql.split("%s")
        sql = "".join(part + (f"${index+1}" if index < count else "") for index, part in enumerate(parts))
        self.child.stdin.write(json.dumps({"sql": sql, "params": params}, default=str) + "\n")
        self.child.stdin.flush()
        response = json.loads(self.child.stdout.readline())
        if "error" in response:
            raise AssertionError((response, sql))
        self.rows = response["rows"]
        for row in self.rows:
            if "occurred_at" in row:
                row["occurred_at"] = datetime.fromisoformat(row["occurred_at"])

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


def run(cur):
    cur.execute("CREATE TABLE saas_tenants (id uuid PRIMARY KEY)")
    cur.execute("""CREATE TABLE saas_crm_native_contacts (
        id uuid PRIMARY KEY,
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id),
        display_name text NOT NULL,
        phone text NOT NULL DEFAULT '',
        archived_at timestamptz,
        UNIQUE (tenant_id,id)
    )""")
    cur.execute("""CREATE INDEX fixture_native_phone
        ON saas_crm_native_contacts(tenant_id,regexp_replace(phone,'[^0-9]','','g'),id)
        WHERE archived_at IS NULL AND phone<>''""")
    migrate(cur)
    migrate(cur)
    tenant_a, tenant_b, contact_a, contact_b, connection, other_connection, duplicate = [str(uuid4()) for _ in range(7)]
    for tenant, contact in [(tenant_a, contact_a), (tenant_b, contact_b)]:
        cur.execute("INSERT INTO saas_tenants VALUES (%s::uuid)", (tenant,))
        cur.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
            VALUES (%s::uuid,%s::uuid,'fixture','050 123 45 67')""", (contact, tenant))

    def put(tenant, event, source=connection):
        cur.execute("BEGIN")
        try:
            row = ingest(cur, tenant_id=tenant, connection_id=source, event=event, azerbaijan=True)
        except BaseException:
            cur.execute("ROLLBACK")
            raise
        cur.execute("COMMIT")
        return row

    first = put(tenant_a, fixture())
    second = put(tenant_b, fixture())
    from_other_connection = put(tenant_a, fixture(), other_connection)
    assert len({first["id"], second["id"], from_other_connection["id"]}) == 3
    assert first["matched"] and second["matched"]

    # The documented webhook arrives without a preceding call.start.
    token = "isolated_test_callback_credential_only"
    body = {"webhook": {"action": "call.finish", "account_id": 3, "user_id": 7},
            "event": {"event_type": 4, "db_call_id": 4321, "direction": 0,
                      "client_number": "0501234567", "start_time": int(NOW.timestamp()),
                      "end_time": int(NOW.timestamp()) + 2, "duration": 2, "answered": 1}}
    def receive():
        cur.execute("BEGIN")
        result = receive_finish(cur, tenant_id=tenant_b, connection_id=connection,
                                expected_account_id=3, expected_digest=callback_digest(token),
                                presented_token=token, body=json.dumps(body).encode(),
                                azerbaijan=True)
        cur.execute("COMMIT")
        return result
    received = receive()
    assert received["matched"] and received["changed"]
    body["event"]["recording"] = "https://media.example.test/fixture.wav"
    assert receive() == dict(received, changed=True)
    assert receive() == dict(received, changed=False)
    cur.execute("SELECT recording_available FROM saas_moizvonki_calls WHERE id=%s::uuid", (received["id"],))
    assert cur.fetchone()["recording_available"] is True

    cur.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
        VALUES (%s::uuid,%s::uuid,'duplicate','+994501234567')""", (duplicate, tenant_a))
    late = put(tenant_a, fixture(recording_available=True))
    repeat = put(tenant_a, fixture())
    assert late == {"id": first["id"], "matched": True, "changed": True}
    assert repeat == {"id": first["id"], "matched": True, "changed": False}
    assert not put(tenant_a, fixture(external_id="ambiguous"))["matched"]
    assert not put(tenant_a, fixture(external_id="unknown", customer_phone="+994501234568"))["matched"]
    cur.execute("DELETE FROM saas_crm_native_contacts WHERE id=%s::uuid", (duplicate,))
    older = put(tenant_a, fixture(external_id="delayed-older", occurred_at=NOW - timedelta(days=1)))
    assert older["matched"]

    # The role service itself is outside this store; enforce its call in unit
    # tests. This exercises the SQL-backed bounded and tenant-specific read.
    authority = ModuleType("tenant_crm_native_access")
    authority.CRMAccessError = PermissionError
    authority.current_access = lambda *args: {"active": True}
    authority.locked_resource = lambda *args: {"id": contact_a} if args[-2:] == (tenant_a, contact_a) else None
    with patch.dict(sys.modules, {authority.__name__: authority}):
        p1 = contact_timeline(cur, tenant_id=tenant_a, contact_id=contact_a, actor=7, limit=2)
        p2 = contact_timeline(cur, tenant_id=tenant_a, contact_id=contact_a, actor=7, limit=2, before=p1["next_before"])
    assert {row["id"] for row in p1["calls"]} == {first["id"], from_other_connection["id"]}
    assert [row["id"] for row in p2["calls"]] == [older["id"]]
    assert any(x["id"] == first["id"] and x["recording_available"] for x in p1["calls"])
    assert all("external_id" not in row and "customer_phone" not in row for row in p1["calls"])

    relations = ModuleType("tenant_dialog_crm_relations")
    route = {"provider": "connect", "conversation_id": "test@s.whatsapp.net"}
    relations._saved_dialog_contact = lambda *args: {"contact_id": contact_a}
    authority.locked_resource = lambda *args: {"id": contact_a, "phone":"050 123 45 67"}
    cfg = Pilot(tenant_a, connection, "999", "", "", "", ("test.example",), True)
    with patch.dict(sys.modules, {authority.__name__: authority, relations.__name__: relations}):
        visible = timeline(cur, cfg, 7, route, low=NOW, high=NOW+timedelta(hours=1))
        assert len(visible)==1 and visible[0]["id"]==first["id"]
        assert len(timeline(cur,cfg,7,route,high=NOW))==1
        assert all(x["moizvonki_call"]["recording_available"] for x in visible)
        assert timeline(cur,cfg,7,dict(route,conversation_id="test@g.us"))==[]
        authority.locked_resource = lambda *args: None
        assert timeline(cur,cfg,7,route)==[]

    cur.execute("DELETE FROM saas_crm_native_contacts WHERE id=%s::uuid", (contact_a,))
    cur.execute("SELECT tenant_id,contact_id FROM saas_moizvonki_calls WHERE id=%s::uuid", (first["id"],))
    assert cur.fetchone() == {"tenant_id": tenant_a, "contact_id": None}
    cur.execute("SELECT count(*)::int AS count FROM saas_moizvonki_calls")
    assert cur.fetchone()["count"] == 7


if __name__ == "__main__":
    assert os.environ.get("PGLITE_NODE_MODULES"), "Set PGLITE_NODE_MODULES to a local test dependency directory"
    bridge = Path(__file__).with_name("moizvonki_pglite_bridge.cjs")
    with subprocess.Popen(["node", str(bridge)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          text=True, encoding="utf-8") as child:
        try:
            run(Cursor(child))
        finally:
            child.stdin.close()
    if child.returncode != 0:
        raise SystemExit(child.returncode)
    print("PASS PGlite: webhook finish, schema, duplicate delivery, late recording, scope, ambiguous phone, timeline and delete")
