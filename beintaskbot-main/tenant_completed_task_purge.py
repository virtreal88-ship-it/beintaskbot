"""One explicitly bounded physical task purge. No provider I/O or broad deletion."""
import asyncio
from dataclasses import asdict
import json
import os
import re
from uuid import uuid4

from aiohttp import web
from tenant_crm_relation_contract import ProviderBinding
from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest
from tenant_platform_core import _connect
from tenant_task_flow import TaskFlowError, _actor, _profiles, _require_schema, query
from tenant_task_purge_marker import lock_tenant, marker, purge_enabled, ready


EXPECTED_NATIVE = 2
EXPECTED_KOMMO = 1754
EXPECTED_HIDDEN = 414


def _match(cur, table, field, tenant, values, clause="", parameters=()):
    if not values:
        return 0
    cur.execute("SELECT to_regclass(%s) IS NOT NULL AS present", (table,))
    if not cur.fetchone()["present"]:
        return 0
    # Expressions/table names are fixed by the callers, never supplied by a request.
    cur.execute(f"""SELECT count(*) AS total FROM {table}
      WHERE tenant_id=%s::uuid AND {field}=ANY(%s::text[]) {clause}""",
      (tenant, values, *parameters))
    return cur.fetchone()["total"]


def _authorized(profile, *, writing=False):
    from contextlib import contextmanager

    @contextmanager
    def transaction():
        tenant = str(profile["tenant_id"])
        if not purge_enabled(tenant):
            raise TaskFlowError("task_purge_unavailable", 404)
        actor = int(_actor(profile["telegram_id"], profile))
        with _connect() as conn:
            # READ COMMITTED intentionally: after the first tenant fence, the
            # snapshot must observe commands/refs committed by earlier writers.
            conn.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
            _require_schema(conn)
            with conn.cursor() as cur:
                if writing:
                    lock_tenant(cur, tenant)
                member, _ = _profiles(cur, tenant, actor)
                cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid", (tenant,))
                actual_owner = (cur.fetchone() or {}).get("owner_telegram_id")
                if member["role"] != "owner" or member["active"] is not True or actor <= 0 or actor != actual_owner:
                    raise TaskFlowError("task_forbidden", 403)
                binding = current_binding(cur, tenant, lock=writing)
                if (not binding and kommo_connected(cur, tenant)) or not ready(cur):
                    raise TaskFlowError("task_purge_unavailable", 409)
                yield cur, tenant, actor, binding
    return transaction()


def _account_context(cur, tenant, binding, rows):
    if binding:
        return binding.account_id, {"mode":"connected", "binding":asdict(binding)}
    # Do not guess from numeric lead IDs or choose the largest group: every
    # retained completed task must point to exactly the same account.
    accounts = {row["account_id"] for row in rows}
    if len(accounts) != 1:
        return None, None
    account = next(iter(accounts))
    if not isinstance(account,str) or not re.fullmatch(r"[a-z0-9][a-z0-9.-]*",account):
        return None, None
    cur.execute("""SELECT provider,status,account_domain,connected_at FROM saas_tenant_integrations
      WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual') ORDER BY provider""",(tenant,))
    hints = cur.fetchall()
    if any(row["status"] == "connected" or row["account_domain"] not in (None,"",account) for row in hints):
        return None, None
    return account, {"mode":"retained", "account":account, "hints":[
        [row["provider"], row["status"], row["account_domain"], str(row["connected_at"])] for row in hints
    ]}


def _verified(tenant, account, row):
    generation=row["connection_generation"]
    if row["account_id"] != account or not isinstance(generation,str) or not generation.startswith(("kommo:", "kommo_manual:")):
        return False
    try:
        binding=ProviderBinding(tenant,"kommo",account,generation)
    except ValueError:
        return False
    raw = row["raw"]
    if not isinstance(raw, dict) or str(raw.get("id")) != str(row["task_id"]):
        return False
    checksum = digest(raw)
    return bool(checksum == row["raw_digest"] and
      row["source_revision"] == digest({
        "binding": asdict(binding),
        "resource": "tasks", "id": str(row["task_id"]), "raw": checksum,
      }) and (row["local_completed"] is True or raw.get("is_completed") is True))


def _candidates(cur,tenant,*,locking=False):
    cur.execute("""SELECT id::text,updated_at FROM saas_crm_native_tasks t
      WHERE tenant_id=%s::uuid AND status='completed' AND archived_at IS NULL
      ORDER BY id LIMIT %s"""+(" FOR UPDATE OF t" if locking else ""), (tenant,EXPECTED_NATIVE+1))
    native=cur.fetchall()

    cur.execute("""SELECT t.kommo_task_id AS task_id,t.raw,p.account_id,p.connection_generation,
       p.source_revision,p.raw_digest,d.deleted_at IS NOT NULL AS hidden,
       s.value->'completed'='true'::jsonb AS local_completed
      FROM saas_crm_tasks t
      LEFT JOIN saas_crm_board_provenance p ON p.tenant_id=t.tenant_id AND p.resource='tasks' AND p.external_id=t.kommo_task_id
      LEFT JOIN saas_crm_kommo_local_state s ON
        (s.tenant_id,s.resource,s.external_id,s.account_id,s.connection_generation)
        =(p.tenant_id,p.resource,p.external_id,p.account_id,p.connection_generation)
      LEFT JOIN saas_crm_deals d ON d.tenant_id=t.tenant_id AND d.kommo_lead_id=t.kommo_lead_id
      WHERE t.tenant_id=%s::uuid AND (t.completed OR s.value->'completed'='true'::jsonb)
      ORDER BY t.kommo_task_id LIMIT %s"""+(" FOR UPDATE OF t" if locking else ""), (tenant,EXPECTED_KOMMO+1))
    return native,cur.fetchall()


def _dependencies(cur,tenant,account,native,kommo,*,writing=False,post_pipeline=False):
    nt=[row["id"] for row in native]
    kt=[str(row["task_id"]) for row in kommo]
    expected_generation={str(row["task_id"]):row["connection_generation"] for row in kommo}
    # The approved fixed cohort has exactly one external-document association
    # for each native task. Own the route/document row locks while checking
    # graph edges and request receipts. Writers locking routes first cannot
    # deadlock the purge: it will fail immediately and re-preview.
    cur.execute("""SELECT d.id::text,d.route_id::text,r.provider,r.source_revision
      FROM saas_external_dialog_documents d JOIN saas_external_dialog_routes r
        ON r.tenant_id=d.tenant_id AND r.id=d.route_id
      WHERE d.tenant_id=%s::uuid AND d.kind='task' AND d.id=ANY(%s::uuid[])
      ORDER BY d.id,d.route_id"""+(" FOR UPDATE OF r,d NOWAIT" if writing else ""),(tenant,nt))
    documents=cur.fetchall()
    exact_documents=len(documents)==len(nt) and {row["id"] for row in documents}==set(nt)
    checks={
      "external_document_scope_changed":0 if exact_documents else 1,
      "native_dialog_routes":_match(cur,"saas_native_task_dialog_routes","task_id::text",tenant,nt),
      "external_document_requests":_match(cur,"saas_external_document_requests","document_id::text",tenant,nt,"AND kind='task'"),
      "external_left_edges":_match(cur,"saas_external_document_edges","left_id::text",tenant,nt,"AND left_kind='task'"),
      "external_right_edges":_match(cur,"saas_external_document_edges","right_id::text",tenant,nt,"AND right_kind='task'"),
      "task_notice_state":_match(cur,"saas_crm_notice_observations","source_key",tenant,kt,"AND kind='task'"),
      "task_notice_events":_match(cur,"saas_crm_notice_events","source_key",tenant,kt,"AND event IN ('task_assigned','task_overdue')"),
      "kommo_dialog_routes":_match(cur,"saas_crm_composed_deal_routes","deal_id",tenant,kt,"AND deal_source='kommo_task'"),
      "customer_overrides":_match(cur,"saas_crm_task_customer_overrides","task_ref",tenant,nt+kt),
      "operator_bindings":_match(cur,"saas_operator_kommo_task_accounts","kommo_task_id::text",tenant,kt),
      "kommo_local_overrides":_match(cur,"saas_crm_kommo_local_state","external_id::text",tenant,kt,"AND resource='tasks'"),
      "native_deal_bindings":_match(cur,"saas_crm_task_deal_bindings","task_ref",tenant,nt,"AND task_source='native'"),
      "risk_findings":_match(cur,"saas_proactive_risk_findings","source_id",tenant,kt,"AND source_kind='crm_task'"),
      "risk_events":_match(cur,"saas_proactive_risk_alert_events","source_id",tenant,kt,"AND source_kind='crm_task'"),
      "kommo_task_audit_refs":_match(cur,"saas_tenant_audit_events","entity_id",tenant,kt,"AND entity_type='kommo_task'"),
    }
    # A future schema may add cascades unknown to this one-time operation.
    # The sole expected direct FK is the native task/dialog mapping checked above.
    cur.execute("""SELECT count(*) AS total FROM pg_constraint
      WHERE contype='f' AND confrelid IN ('saas_crm_native_tasks'::regclass,'saas_crm_tasks'::regclass)
        AND NOT (confrelid='saas_crm_native_tasks'::regclass
              AND conrelid='saas_native_task_dialog_routes'::regclass AND confdeltype='c')""")
    checks["unexpected_schema_refs"]=cur.fetchone()["total"]
    cur.execute("""SELECT count(*) AS total FROM pg_constraint
      WHERE contype='f' AND confrelid='saas_external_dialog_documents'::regclass
        AND NOT (conrelid='saas_external_document_edges'::regclass AND confdeltype IN ('a','r'))""")
    checks["unexpected_external_document_refs"]=cur.fetchone()["total"]

    # Old unbound rows and even terminal replay receipts are blockers, not
    # silently deleted: the cohort approved for this operation had none.
    cur.execute("""SELECT count(*) AS total FROM saas_task_commands c WHERE c.tenant_id=%s::uuid AND
      %s::text[] && ARRAY[c.state#>>'{board_payload,task_id}',c.state#>>'{completion_input,task_id}',
        c.state#>>'{result,task_id}',c.state#>>'{result,task,id}',c.state#>>'{task_id}',
        c.state#>>'{task_input,task_id}',CASE WHEN c.state->>'board_entity'='tasks' THEN c.state->>'board_id' END]""",
      (tenant,nt+kt))
    checks["commands"]=cur.fetchone()["total"]

    cur.execute("""SELECT task_ref,task_account,task_generation,revision::text AS revision
       FROM saas_crm_task_deal_bindings WHERE tenant_id=%s::uuid AND task_source='kommo'
       AND task_ref=ANY(%s::text[]) ORDER BY task_ref,task_account,task_generation""",(tenant,kt))
    links=cur.fetchall()
    checks["unapproved_deal_bindings"]=sum(r["task_account"]!=account or
      r["task_generation"]!=expected_generation[r["task_ref"]] for r in links)
    if post_pipeline and checks["native_deal_bindings"]:
        # Native relation writers first lock the native task. The purge
        # already holds those rows and locks the exact relationship next.
        cur.execute("""SELECT b.task_ref,b.revision::text AS revision,b.deal_ref,
              (b.task_account='' AND b.task_generation='' AND b.deal_account=''
               AND b.deal_generation='' AND b.deal_source='native'
               AND d.id IS NOT NULL AND t.deal_id=d.id) AS verified
          FROM saas_crm_task_deal_bindings b
          JOIN saas_crm_native_tasks t ON t.tenant_id=b.tenant_id AND t.id::text=b.task_ref
          LEFT JOIN saas_crm_native_deals d ON d.tenant_id=b.tenant_id AND d.id::text=b.deal_ref
          WHERE b.tenant_id=%s::uuid AND b.task_source='native' AND b.task_ref=ANY(%s::text[])
          ORDER BY b.task_ref,b.revision"""+(" FOR UPDATE OF b NOWAIT" if writing else ""), (tenant,nt))
        exact=cur.fetchall()
        if (len(exact)==checks["native_deal_bindings"]<=len(native)
                and len({row["task_ref"] for row in exact})==len(exact)
                and all(row["verified"] for row in exact)):
            checks["native_deal_bindings"]=0
            links.extend({**row,"task_source":"native"} for row in exact)
    return {key:value for key,value in checks.items() if value},links,documents


def _post_pipeline_audit(cur,tenant):
    # The original interlock requires the pipeline to still exist. The
    # remainder mode requires the opposite, including its exact CRM audit.
    from tenant_hidden_kommo_pipeline_purge import (
        EXPECTED_PIPELINE, EXPECTED_EXACT_MESSAGES, EXPECTED_EXACT_READ_CURSORS)
    pipeline=os.getenv("CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID","").strip()
    if not re.fullmatch(r"[1-9][0-9]{0,17}",pipeline):
        return None,0
    deals,tasks,opened=EXPECTED_PIPELINE
    cur.execute("""SELECT id::text FROM saas_tenant_audit_events
        WHERE tenant_id=%s::uuid AND action='kommo_hidden_pipeline_purged_in_crm'
          AND entity_type='purge_batch'
          AND payload->>'deal_count'=%s AND payload->>'task_count'=%s
          AND payload->>'open_task_count'=%s AND payload->>'deleted_messages'=%s
          AND payload->>'operator_read_cursors'=%s
          AND NOT EXISTS(SELECT 1 FROM saas_crm_deals
                         WHERE tenant_id=%s::uuid AND pipeline_id=%s)
        ORDER BY id LIMIT 2""",
        (tenant,str(deals),str(tasks),str(opened),str(EXPECTED_EXACT_MESSAGES),
         str(EXPECTED_EXACT_READ_CURSORS),tenant,int(pipeline)))
    rows=cur.fetchall()
    return (rows[0]["id"],tasks-opened) if len(rows)==1 else (None,0)


def _plan(cur,tenant,actor,binding,*,writing=False):
    native,kommo=_candidates(cur,tenant,locking=writing)
    account,context=_account_context(cur,tenant,binding,kommo)
    invalid=sum(not account or not _verified(tenant,account,row) for row in kommo)
    settings={"native":len(native),"kommo":len(kommo),"hidden":sum(r["hidden"] for r in kommo),
              "unverified":invalid,"fingerprint":None}
    post_pipeline=os.getenv("CRM_COMPLETED_TASK_PURGE_POST_PIPELINE","")=="1"
    if post_pipeline:
        audit_id,removed_completed=_post_pipeline_audit(cur,tenant)
        if not audit_id:
            settings["blockers"]={"pipeline_purge_not_verified":1}
            return settings,native,kommo,[],[],account
    else:
        audit_id=None
        removed_completed=0
    if (len(native),len(kommo),settings["hidden"])!=(EXPECTED_NATIVE,EXPECTED_KOMMO-removed_completed,EXPECTED_HIDDEN) or invalid:
        if not account and kommo:
            settings["blockers"]={"unverified_account_lineage":1}
        return settings,native,kommo,[],[],account
    if writing:
        # Commands acquire session locks before the tenant lock. Never wait
        # in reverse order, and hold all candidate locks until this transaction commits.
        cur.execute("""SELECT bool_and(pg_try_advisory_xact_lock(hashtextextended(k,0))) AS locked
          FROM unnest(%s::text[]) AS key(k)""",
          ([f"task-complete:{tenant}:{r['task_id']}" for r in kommo],))
        if cur.fetchone()["locked"] is not True:
            raise TaskFlowError("task_purge_busy",409)

    from psycopg.errors import LockNotAvailable
    try:
        blockers,links,documents=_dependencies(cur,tenant,account,native,kommo,writing=writing,post_pipeline=post_pipeline)
    except LockNotAvailable:
        raise TaskFlowError("task_purge_busy",409) from None
    if blockers:
        settings["blockers"]=blockers
        return settings,native,kommo,links,documents,account

    settings["fingerprint"]=digest(["completed_physical_purge_v2",tenant,actor,context,audit_id,
      [[r["id"],str(r["updated_at"])] for r in native],
      [[r["task_id"],r["source_revision"],r["connection_generation"],r["hidden"]] for r in kommo],links,documents])
    return settings,native,kommo,links,documents,account


def preview(profile):
    with _authorized(profile) as (cur,tenant,actor,binding):
        return _plan(cur,tenant,actor,binding)[0]


def execute(profile,fingerprint):
    if not isinstance(fingerprint,str) or not re.fullmatch(r"[a-f0-9]{64}",fingerprint):
        raise TaskFlowError("task_purge_invalid_confirmation")
    with _authorized(profile,writing=True) as (cur,tenant,actor,binding):
        plan,native,kommo,links,documents,account=_plan(cur,tenant,actor,binding,writing=True)
        if plan["fingerprint"]!=fingerprint:
            raise TaskFlowError("task_purge_scope_changed",409)
        from tenant_hidden_kommo_pipeline_purge import require_before_completed_purge
        if os.getenv("CRM_COMPLETED_TASK_PURGE_POST_PIPELINE","")!="1":
            try:
                require_before_completed_purge(cur,tenant,actor,account,kommo)
            except (OSError,ValueError):
                raise TaskFlowError("task_purge_pipeline_receipt_required",409) from None
        ids=[int(r["task_id"]) for r in kommo]
        revisions=[r["source_revision"] for r in kommo]
        hashes=[marker(tenant,account,ident) for ident in ids]
        cur.execute("""INSERT INTO saas_crm_task_purge_markers(tenant_id,task_digest,account_task_digest)
          SELECT %s::uuid,digest,account_digest FROM unnest(%s::text[],%s::text[]) AS m(digest,account_digest)
          ON CONFLICT DO NOTHING""",(tenant,[h[0] for h in hashes],[h[1] for h in hashes]))

        native_links=[r for r in links if r.get("task_source")=="native"]
        links=[r for r in links if r.get("task_source")!="native"]
        cur.execute("""DELETE FROM saas_crm_task_deal_bindings d USING unnest(%s::text[],%s::text[]) AS v(id,revision)
          WHERE d.tenant_id=%s::uuid AND d.task_source='kommo' AND d.task_account=%s AND d.task_ref=v.id
            AND d.revision::text=v.revision RETURNING d.task_ref""",
          ([r["task_ref"] for r in links],[r["revision"] for r in links],tenant,account))
        if len(cur.fetchall())!=len(links):
            raise TaskFlowError("task_purge_scope_changed",409)

        cur.execute("""DELETE FROM saas_crm_board_provenance p USING unnest(%s::bigint[],%s::text[]) AS v(id,revision)
          WHERE p.tenant_id=%s::uuid AND p.resource='tasks' AND p.account_id=%s AND p.external_id=v.id
            AND p.source_revision=v.revision RETURNING p.external_id""",(ids,revisions,tenant,account))
        if len(cur.fetchall())!=len(ids):
            raise TaskFlowError("task_purge_scope_changed",409)
        cur.execute("""DELETE FROM saas_crm_tasks WHERE tenant_id=%s::uuid AND completed
          AND kommo_task_id=ANY(%s::bigint[]) RETURNING kommo_task_id""",(tenant,ids))
        if len(cur.fetchall())!=len(ids):
            raise TaskFlowError("task_purge_scope_changed",409)
        if native_links:
            cur.execute("""DELETE FROM saas_crm_task_deal_bindings b
              USING unnest(%s::text[],%s::text[],%s::text[]) AS v(task,revision,deal)
              WHERE b.tenant_id=%s::uuid AND b.task_source='native' AND b.task_ref=v.task
                AND b.task_account='' AND b.task_generation='' AND b.revision::text=v.revision
                AND b.deal_source='native' AND b.deal_ref=v.deal AND b.deal_account='' AND b.deal_generation=''
              RETURNING b.task_ref""",
              ([r["task_ref"] for r in native_links],[r["revision"] for r in native_links],
               [r["deal_ref"] for r in native_links],tenant))
            if {r["task_ref"] for r in cur.fetchall()}!={r["task_ref"] for r in native_links}:
                raise TaskFlowError("task_purge_scope_changed",409)
        # Only the association rows go away. Other document kinds, the
        # root route/phone records and every message are intentionally intact.
        cur.execute("""DELETE FROM saas_external_dialog_documents d
          USING unnest(%s::uuid[],%s::uuid[]) AS v(task_id,route_id)
          WHERE d.tenant_id=%s::uuid AND d.kind='task' AND d.id=v.task_id AND d.route_id=v.route_id
          RETURNING d.id""",
          ([row["id"] for row in documents],[row["route_id"] for row in documents],tenant))
        if len(cur.fetchall())!=len(documents):
            raise TaskFlowError("task_purge_scope_changed",409)
        cur.execute("""DELETE FROM saas_crm_native_tasks WHERE tenant_id=%s::uuid AND status='completed'
          AND archived_at IS NULL AND id=ANY(%s::uuid[]) RETURNING id""",(tenant,[r["id"] for r in native]))
        if len(cur.fetchall())!=len(native):
            raise TaskFlowError("task_purge_scope_changed",409)
        cur.execute("""DELETE FROM saas_tenant_audit_events
           WHERE tenant_id=%s::uuid AND entity_type='native_task' AND entity_id=ANY(%s::text[])""",
           (tenant,[r["id"] for r in native]))
        if os.getenv("CRM_COMPLETED_TASK_PURGE_POST_PIPELINE","")=="1":
            rem_native,rem_kommo=_candidates(cur,tenant)
            from tenant_task_purge_marker import skip_ids
            if rem_native or rem_kommo or skip_ids(cur,tenant,ids)!=set(ids):
                raise TaskFlowError("task_purge_postflight_failed",409)
        batch=str(uuid4())
        counts={"native":len(native),"kommo":len(kommo),"hidden":plan["hidden"]}
        cur.execute("""INSERT INTO saas_tenant_audit_events
          (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
          VALUES (%s::uuid,%s::uuid,%s,'completed_task_batch_purged','task_purge_batch',%s,%s::jsonb)""",
          (str(uuid4()),tenant,actor,batch,json.dumps(counts)))
        return {"purged":len(native)+len(kommo),"local_only":True,**counts}



def handler(*,member,origin,logger):
    async def route(request):
        headers={"Cache-Control":"no-store"}
        try:
            profile=member(request)
            if not profile or profile.get("role")!="owner":
                raise TaskFlowError("task_forbidden",403)
            query(request,profile,required=True)
            if request.method=="GET":
                result=await asyncio.to_thread(preview,profile)
            else:
                if request.content_type!="application/json" or request.headers.get("Origin","").rstrip("/")!=origin.rstrip("/"):
                    raise TaskFlowError("task_forbidden",403)
                try:
                    data=await request.json()
                except ValueError:
                    raise TaskFlowError("task_purge_invalid_confirmation") from None
                if not isinstance(data,dict) or set(data)!={"fingerprint"}:
                    raise TaskFlowError("task_purge_invalid_confirmation")
                result=await asyncio.to_thread(execute,profile,data["fingerprint"])
            return web.json_response({"success":True,**result},headers=headers)
        except TaskFlowError as error:
            return web.json_response({"success":False,"error":error.code},status=error.status,headers=headers)
        except Exception:
            logger.exception("Completed task physical purge unavailable")
            return web.json_response({"success":False,"error":"task_purge_unavailable"},status=503,headers=headers)
    return route
