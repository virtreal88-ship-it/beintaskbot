"""Explicit, revision-fenced CRM unlink for retained Kommo task relations."""
import re
from uuid import uuid4

from tenant_crm_relation_identity import current_binding, kommo_connected
from tenant_kommo_board_provenance import digest, require
from tenant_kommo_local_state import audit
from tenant_kommo_task_offline import lookup
from tenant_policy import TenantPolicy, positive_id
from tenant_task_flow import TaskFlowError, _attempt, _positive, _rows


def project(cur, profile, row, info, raw):
    binding, proof, _overlay, allowed = info
    override = row.pop("_retained_contact_override", None)
    legacy_known = "_retained_inherited_contact" in row
    legacy_contact = row.pop("_retained_inherited_contact", None)
    if not allowed or override is None or not TenantPolicy(profile).allows_action("customers","view"):
        return
    from tenant_retained_task_customer import source_domains
    from tenant_task_deal_binding import _target
    domains = source_domains(cur,binding.tenant_id)
    if domains and domains != {binding.account_id}:
        return
    explicit = override.get("contact_selected")
    linked = row.get("related_contact")
    # For snapshot-only older customers, keep unlink available without guessing
    # a CRM customer. Verify the original deal independently before enabling.
    original = row.get("kommo_lead_id")
    raw_lead = positive_id(raw.get("entity_id")) if isinstance(raw,dict) and raw.get("entity_type") in ("leads",2,"2") else 0
    if bool(original) != bool(raw_lead) or (original and positive_id(original) != raw_lead):
        return
    original_verified = False
    if not explicit and not legacy_known and original and row.get("deal_readable"):
        original_verified = bool(_target(cur,profile,"kommo",original,binding))
    if explicit or legacy_known:
        visible = bool(linked)
        empty = not (override.get("linked_contact_id") if explicit else legacy_contact)
    else:
        visible = bool((row.get("customer_name") or row.get("customer_phone")) and (
            original_verified or override.get("customer_name") or override.get("customer_phone")))
        empty = not original or original_verified
    token_parts = [proof,profile["telegram_id"],str(override.get("edit_revision") or ""),
                   override.get("linked_contact_id"),legacy_known,legacy_contact,original]
    if visible:
        fallback_value = None if explicit or legacy_known else [row.get("customer_name"),row.get("customer_phone")]
        row["offline_unlink"] = {"contact":digest(["unlink_contact",*token_parts,fallback_value])}
    if visible or empty:
        row["offline_customer_revision"] = digest(["select_contact",*token_parts])


def save_retained_contact(cur, member, ident, binding, contact):
    cur.execute("""INSERT INTO saas_crm_task_customer_overrides
      (tenant_id,source,task_ref,account_id,connection_generation,contact_selected,linked_contact_id,edit_revision)
      VALUES (%s::uuid,'kommo',%s,%s,%s,TRUE,%s::uuid,%s)
      ON CONFLICT (tenant_id,source,task_ref,account_id,connection_generation)
        DO UPDATE SET contact_selected=TRUE,linked_contact_id=EXCLUDED.linked_contact_id,
          customer_name=NULL,customer_phone=NULL,edit_revision=EXCLUDED.edit_revision,updated_at=now()""",
        (member["tenant_id"],ident,binding.account_id,binding.connection_generation,contact,uuid4()))


def retained_task_authority(cur, member, ident, *, write=False, relation):
    tenant = str(member["tenant_id"])
    if current_binding(cur,tenant,lock=False) or kommo_connected(cur,tenant):
        raise TaskFlowError("board_source_sync_required",409)
    cur.execute("""SELECT raw,kommo_lead_id FROM saas_crm_tasks WHERE tenant_id=%s::uuid
        AND kommo_task_id=%s""" + (" FOR UPDATE" if write else ""),(tenant,int(ident)))
    cached = cur.fetchone()
    if not cached:
        raise TaskFlowError("task_forbidden",403)
    if relation != "contact":
        raise TaskFlowError("task_forbidden",403)
    rows = _rows(cur,member,"kommo",task_id=ident)
    if not rows or not rows[0].get("offline_edit_revision"):
        raise TaskFlowError("task_forbidden",403)
    row = rows[0]
    info = lookup(cur,member,[{**row,**cached}],known_offline=True,detail=True).get(ident)
    if not info or not info[3]:
        raise TaskFlowError("board_source_sync_required",409)
    binding, proof, _, _ = info
    if write:
        require(cur,binding,"tasks",ident,proof)
    return binding,row


def unlink(profile, body):
    if not isinstance(body,dict) or set(body) != {"task_id","expected_revision","relation"}:
        raise TaskFlowError("board_invalid_request")
    ident, expected, relation = (body[key] for key in ("task_id","expected_revision","relation"))
    if (not isinstance(ident,str) or not isinstance(expected,str)
            or not re.fullmatch("[a-f0-9]{64}",expected)
            or relation != "contact"):
        raise TaskFlowError("board_invalid_request")
    ident = _positive(ident)

    def operation(cur, member, _profiles):
        binding,row = retained_task_authority(cur,member,ident,write=True,relation=relation)
        if row.get("offline_unlink",{}).get(relation) != expected:
            raise TaskFlowError("board_conflict",409)
        save_retained_contact(cur,member,ident,binding,None)
        audit(cur,binding,int(member["telegram_id"]),"kommo_task_offline_unlink","kommo_task",int(ident),
              {"relation":relation,"connection_generation":binding.connection_generation})
        fresh = _rows(cur,member,"kommo",task_id=ident)[0]
        return {"local_only":True,"unlinked":relation,"task":fresh}

    return _attempt(profile,operation,lock_binding=True)
