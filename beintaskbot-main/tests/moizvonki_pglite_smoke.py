"""Run the internal store on an in-memory PGlite / PostgreSQL engine.

Install @electric-sql/pglite in a temporary directory, then run:
PGLITE_NODE_MODULES=/tmp/moiz-test/node_modules python tests/moizvonki_pglite_smoke.py
"""
from contextlib import nullcontext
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
from tenant_moizvonki_crm import Pilot, timeline, _contact_read
from tenant_moizvonki_provider import ProviderAccessError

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
    cur.execute("""CREATE TABLE saas_crm_native_contact_identities (
        tenant_id uuid NOT NULL,
        identity_type text NOT NULL,
        identity_value text NOT NULL,
        contact_id uuid NOT NULL,
        PRIMARY KEY(tenant_id,identity_type,identity_value),
        FOREIGN KEY(tenant_id,contact_id) REFERENCES saas_crm_native_contacts(tenant_id,id)
            ON DELETE CASCADE
    )""")
    migrate(cur)
    migrate(cur)
    tenant_a, tenant_b, contact_a, contact_b, connection, other_connection, duplicate = [str(uuid4()) for _ in range(7)]
    for tenant, contact in [(tenant_a, contact_a), (tenant_b, contact_b)]:
        cur.execute("INSERT INTO saas_tenants VALUES (%s::uuid)", (tenant,))
        cur.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone)
            VALUES (%s::uuid,%s::uuid,'fixture','050 123 45 67')""", (contact, tenant))

    def put(tenant, event, source=connection, *, create=False):
        cur.execute("BEGIN")
        try:
            row = ingest(cur, tenant_id=tenant, connection_id=source, event=event, azerbaijan=True, create_contact=create)
        except BaseException:
            cur.execute("ROLLBACK")
            raise
        cur.execute("COMMIT")
        return row

    first = put(tenant_a, fixture(employee_ref="user:1"))
    second = put(tenant_b, fixture())
    from_other_connection = put(tenant_a, fixture(), other_connection)
    assert len({first["id"], second["id"], from_other_connection["id"]}) == 3
    assert first["matched"] and second["matched"]

    new_phone = "+994501234569"
    starter = fixture(external_id="new-call-customer", customer_phone=new_phone, customer_name="Synthetic Caller")
    assert put(tenant_a, starter, create=True)["matched"]
    assert not put(tenant_a, starter, create=True)["changed"]
    assert put(tenant_a, fixture(external_id="second-call-customer", customer_phone=new_phone),
               other_connection, create=True)["matched"]
    cur.execute("SELECT count(*) AS n FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND phone=%s",
                (tenant_a, new_phone))
    assert int(cur.fetchone()["n"]) == 1
    cur.execute("SELECT display_name FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid AND phone=%s", (tenant_a,new_phone))
    assert cur.fetchone()["display_name"]=="Synthetic Caller"
    cur.execute("DELETE FROM saas_moizvonki_calls WHERE customer_phone=%s", (new_phone,))
    cur.execute("DELETE FROM saas_crm_native_contacts WHERE phone=%s", (new_phone,))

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
    assert not put(tenant_a, fixture(external_id="ambiguous"), create=True)["matched"]
    assert not put(tenant_a, fixture(external_id="unknown", customer_phone="+994501234568"))["matched"]
    cur.execute("DELETE FROM saas_crm_native_contacts WHERE id=%s::uuid", (duplicate,))
    older = put(tenant_a, fixture(external_id="delayed-older", occurred_at=NOW - timedelta(days=1)))
    assert older["matched"]

    # A verified WhatsApp linkage preserves the canonical contact after a display-phone edit.
    cur.execute("""INSERT INTO saas_crm_native_contact_identities
        (tenant_id,identity_type,identity_value,contact_id)
        VALUES (%s::uuid,'whatsapp_phone','994501234567',%s::uuid)""", (tenant_a, contact_a))
    cur.execute("UPDATE saas_crm_native_contacts SET phone='+994501777777' WHERE id=%s::uuid", (contact_a,))
    historical_identity = put(tenant_a, fixture(external_id="verified-phone-after-display-edit"), create=True)
    cur.execute("SELECT contact_id FROM saas_moizvonki_calls WHERE id=%s::uuid", (historical_identity["id"],))
    assert str(cur.fetchone()["contact_id"]) == contact_a
    cur.execute("DELETE FROM saas_moizvonki_calls WHERE id=%s::uuid", (historical_identity["id"],))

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
    ch1,ch2=str(uuid4()),str(uuid4())
    route = {"provider": "connect", "conversation_id": "test@s.whatsapp.net", "channel_id":ch1}
    other_route = {**route,"channel_id":ch2}
    cur.execute("CREATE TABLE saas_dialog_source_members(tenant_id uuid,employee_id bigint,source_id uuid,provider text)")
    cur.execute("CREATE TABLE saas_tenant_members(tenant_id uuid,telegram_id bigint,active boolean)")
    cur.execute("CREATE TABLE saas_connect_channels(tenant_id uuid,connect_channel_id uuid,active boolean)")
    for actor,channel in ((7,ch1),(8,ch2)):
        cur.execute("INSERT INTO saas_dialog_source_members VALUES (%s::uuid,%s,%s::uuid,'connect')",(tenant_a,actor,channel))
        cur.execute("INSERT INTO saas_tenant_members VALUES (%s::uuid,%s,true)",(tenant_a,actor))
        cur.execute("INSERT INTO saas_connect_channels VALUES (%s::uuid,%s::uuid,true)",(tenant_a,channel))
    other_call=put(tenant_a,fixture(external_id="colleague",employee_ref="user:2",recording_available=True))
    mapping=json.dumps({"user:1":{"employee":7,"channel":ch1},"user:2":{"employee":8,"channel":ch2}})
    core=ModuleType("tenant_platform_core")
    class Connection:
        def cursor(self):
            return nullcontext(cur)
    core._connect=lambda: nullcontext(Connection())
    relations._saved_dialog_contact = lambda *args: {"contact_id": contact_a}
    authority.locked_resource = lambda *args: {"id": contact_a, "phone":"050 123 45 67"}
    cfg = Pilot(tenant_a, connection, "999", "", "", "", ("test.example",), True)
    authority.current_access=lambda _cur,_tenant,actor,*args: {"role":"owner" if actor==9 else "operator"}
    with patch.dict(os.environ,{"BEINONE_MOIZVONKI_EMPLOYEE_ROUTES":mapping}), patch.dict(
        sys.modules, {authority.__name__: authority, relations.__name__: relations, core.__name__:core}
    ):
        visible = timeline(cur, cfg, 7, route, low=NOW, high=NOW+timedelta(hours=1))
        assert len(visible)==1 and visible[0]["id"]==first["id"]
        assert timeline(cur,cfg,7,route,high=NOW)==[]
        assert [x['id'] for x in timeline(cur,cfg,8,other_route)]==[other_call['id']]
        assert timeline(cur,cfg,7,other_route)==[]
        assert timeline(cur,cfg,8,route)==[]
        owner={'tenant_id':tenant_a,'telegram_id':9}
        employee={**owner,'telegram_id':7}
        assert {x['id'] for x in _contact_read(cfg,owner,contact_a)['calls']} >= {first['id'],other_call['id']}
        assert [x['id'] for x in _contact_read(cfg,employee,contact_a)['calls']]==[first['id']]
        assert _contact_read(cfg,employee,contact_a,first['id'])=="fixture-1"
        try:
            _contact_read(cfg,employee,contact_a,other_call['id'])
        except ProviderAccessError:
            pass
        else:
            raise AssertionError("other employee playback was allowed")
        cur.execute("UPDATE saas_tenant_members SET active=false WHERE telegram_id=7")
        assert timeline(cur,cfg,7,route)==[]
        assert _contact_read(cfg,employee,contact_a)['calls']==[]
        assert all(x["moizvonki_call"]["recording_available"] for x in visible)
        assert timeline(cur,cfg,7,dict(route,conversation_id="test@g.us"))==[]
        authority.locked_resource = lambda *args: None
        assert timeline(cur,cfg,7,route)==[]

    # The shared support identity appears on one channel only and requires
    # a current source grant plus membership in the explicit two-person list.
    support=str(uuid4())
    cur.execute("INSERT INTO saas_connect_channels VALUES (%s::uuid,%s::uuid,true)",(tenant_a,support))
    support_event=put(tenant_a,fixture(external_id="team-call",employee_ref="user:3",recording_available=True))
    for actor in (41,42,43):
        cur.execute("INSERT INTO saas_tenant_members VALUES (%s::uuid,%s,true)",(tenant_a,actor))
        cur.execute("INSERT INTO saas_dialog_source_members VALUES (%s::uuid,%s,%s::uuid,'connect')",(tenant_a,actor,support))
    team_mapping=json.dumps({**json.loads(mapping),"user:3":{"employees":[41,42],"channel":support}})
    authority.locked_resource=lambda *args: {"id":contact_a,"phone":"0501234567"}
    support_route={**route,"channel_id":support}
    with patch.dict(os.environ,{"BEINONE_MOIZVONKI_EMPLOYEE_ROUTES":team_mapping}), patch.dict(
        sys.modules,{authority.__name__:authority,relations.__name__:relations,core.__name__:core}
    ):
        for actor in (41,42):
            assert [x['id'] for x in timeline(cur,cfg,actor,support_route)]==[support_event['id']]
            assert not timeline(cur,cfg,actor,other_route)
            assert _contact_read(cfg,{'tenant_id':tenant_a,'telegram_id':actor},contact_a,support_event['id'])=="team-call"
        assert not timeline(cur,cfg,43,support_route)
        cur.execute("DELETE FROM saas_dialog_source_members WHERE tenant_id=%s::uuid AND employee_id=41",(tenant_a,))
        assert not timeline(cur,cfg,41,support_route)
        assert [x['id'] for x in timeline(cur,cfg,42,support_route)]==[support_event['id']]

    cur.execute("DELETE FROM saas_crm_native_contacts WHERE id=%s::uuid", (contact_a,))
    cur.execute("SELECT tenant_id,contact_id FROM saas_moizvonki_calls WHERE id=%s::uuid", (first["id"],))
    assert cur.fetchone() == {"tenant_id": tenant_a, "contact_id": None}
    cur.execute("SELECT count(*)::int AS count FROM saas_moizvonki_calls")
    assert cur.fetchone()["count"] == 9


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
