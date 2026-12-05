"""Exact mapping on disposable PostgreSQL with synthetic evidence only."""
import json

import pytest
from test_tenant_support_inbox import database,db
from test_tenant_zernio_projection import A,CA,ACCOUNT,consume,deliver,event,fixture
from tenant_external_dialog_route import attest
import tenant_zernio_dialog_mapping as mapping
import tenant_zernio_inbox as inbox


def trust(tenant,source,account,epoch,ordinal):
    return (tenant,source,account,ordinal)==(A,CA,ACCOUNT,1)


@pytest.fixture
def scoped(db):
    with db.cursor() as c:
        epoch=fixture(c)
        inbox.set_active(c,A,CA,epoch,active=True)
        c.execute("CREATE SCHEMA tiktok_legacy_archive")
        for ddl in """CREATE TABLE tiktok_legacy_archive.heads (tenant uuid,account uuid,ordinal bigint);
            CREATE TABLE tiktok_legacy_archive.snapshots (tenant uuid,account uuid,ordinal bigint,complete boolean);
            CREATE TABLE tiktok_legacy_archive.records (tenant uuid,account uuid,ordinal bigint,
              table_name text,fields jsonb)""".split(";"):
            c.execute(ddl)
        c.execute("INSERT INTO tiktok_legacy_archive.heads VALUES(%s::uuid,%s::uuid,1)",(A,CA))
        c.execute("INSERT INTO tiktok_legacy_archive.snapshots VALUES(%s::uuid,%s::uuid,1,TRUE)",(A,CA))
        mapping.migrate(c)
        row(c,"account_generations",generation="a"*32)
        row(c,"threads",thread="old-thread")
        row(c,"thread_peers",thread="old-thread",peer="legacy-handle")
        row(c,"dm_peer_identity",thread="old-thread",peer="legacy-handle",uid="789",generation="a"*32)
        row(c,"messages",thread="old-thread",message="123",outgoing=0,body="must_not_copy")
        observation(c,epoch,1)
    return db,epoch


def row(c,table,**fields):
    c.execute("INSERT INTO tiktok_legacy_archive.records VALUES(%s::uuid,%s::uuid,1,%s,%s::jsonb)",
              (A,CA,table,json.dumps(fields)))


def observation(c,ep,seq,*,thread="new-thread",pid="789",native="123"):
    value=event(seq=seq,external=f"opaque-{seq}",native=native,thread=thread)
    value["conversation"]["participantId"]=pid
    deliver(c,ep,value)
    consume(c,ep)


def reconcile(c,ep,*,callback=trust):
    return mapping.reconcile(c,A,CA,ACCOUNT,ep,"new-thread",namespace_verified=callback)


def test_requires_exact_namespace_and_preserves_legacy_attestation(scoped):
    conn,epoch=scoped
    with conn.cursor() as c:
        assert reconcile(c,epoch,callback=None)["reason"]=="native_namespace_unverified"
        found=reconcile(c,epoch)
        assert found["status"]=="matched"
        assert found["old_revision"]==attest(found["old_route"],{
            "peer":"legacy-handle","thread":"old-thread","generation":"a"*32})["source_revision"]
        assert "must_not_copy" not in repr(found)
        c.execute("SELECT * FROM saas_zernio_tiktok_dialog_mappings")
        rows=c.fetchall()
        assert len(rows)==1 and rows[0]["evidence_count"]==1
        assert "must_not_copy" not in repr(rows)
        assert reconcile(c,epoch)==found


def test_ambiguous_ids_both_directions(scoped):
    conn,epoch=scoped
    with conn.cursor() as c:
        observation(c,epoch,2,thread="other-new",pid="867")
        assert reconcile(c,epoch)["reason"]=="ambiguous_native_message"
        row(c,"messages",thread="other-old",message="123",outgoing=0)
        assert reconcile(c,epoch)["status"]=="conflict"
        c.execute("SELECT old_thread,old_revision FROM saas_zernio_tiktok_dialog_mappings")
        assert c.fetchone()=={"old_thread":None,"old_revision":None}


def test_numeric_participant_conflict_opaque_id_never_compared(scoped):
    conn,epoch=scoped
    with conn.cursor() as c:
        c.execute("UPDATE saas_zernio_tiktok_conversations SET participant_id='987'")
        assert reconcile(c,epoch)["reason"]=="native_participant_mismatch"
        c.execute("UPDATE saas_zernio_tiktok_conversations SET participant_id='legacy-handle'")
        assert reconcile(c,epoch)["status"]=="matched"
        c.execute("UPDATE tiktok_legacy_archive.records SET fields=fields || '{\"uid\":\"\"}'::jsonb WHERE table_name='dm_peer_identity'")
        assert reconcile(c,epoch)["reason"]=="ambiguous_legacy_participant"


def test_exact_active_generation_and_completed_archive_required(scoped):
    conn,epoch=scoped
    with conn.cursor() as c:
        assert reconcile(c,epoch)["status"]=="matched"
        c.execute("UPDATE tiktok_legacy_archive.snapshots SET complete=FALSE")
        assert reconcile(c,epoch)["reason"]=="no_completed_archive"
        inbox.set_active(c,A,CA,epoch,active=False)
        assert reconcile(c,epoch)["reason"]=="binding_not_active"
