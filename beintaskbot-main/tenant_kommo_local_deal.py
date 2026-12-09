"""CRM-only Kommo stage commands; provider snapshots remain authoritative for ACL."""
import hashlib
import json
import uuid
from dataclasses import asdict

from tenant_crm_relation_identity import current_binding
from tenant_kommo_board_provenance import digest, require
from tenant_kommo_deal_move import destination, stage_choices
from tenant_kommo_local_state import audit, read, write
from tenant_task_commands import TaskCommandStore
from tenant_task_flow import TaskFlowError, _profiles
from tenant_policy import TenantPolicy


def revision(proof, overlay):
    return digest([proof, overlay['revision']]) if overlay and overlay.get('revision') else proof


def project(row, overlay, proof):
    if overlay and overlay.get('revision'):
        row = {**row, **{k: overlay[k] for k in ('status_id','pipeline_id','stage_name')}, 'local_only': True}
    if proof and overlay and isinstance(overlay.get('customer'),dict):
        customer=overlay['customer']
        changes={}
        if isinstance(customer.get('name'),str):
            changes['contact_name']=customer['name']
        if isinstance(customer.get('phone'),str):
            changes.update(phone=customer['phone'],contact_phone=customer['phone'])
        if changes:
            row={**row,**changes}
    if proof and isinstance((overlay or {}).get('deal_fields'),dict):
        title=overlay['deal_fields'].get('title')
        if isinstance(title,str) and title:
            row={**row,'name':title}
    return {**row, 'source_revision': revision(proof, overlay) if proof else None}


def stage_value(profile, pipeline, stage):
    board = TenantPolicy(profile).deal_board()
    name = next((s.get('name', '') for p in board if int(p['pipeline_id']) == pipeline
                 for s in p.get('stages', []) if int(s['stage_id']) == stage), '')
    return dict(pipeline_id=pipeline, status_id=stage, stage_name=name, revision=str(uuid.uuid4()))


def locked_snapshot(cur, binding, ident):
    proof = require(cur, binding, 'leads', ident, None, allow_latest=True)
    cur.execute("""SELECT tenant_id,pipeline_id,status_id,raw,deleted_at,contact_name,phone,name FROM saas_crm_deals
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s""",(binding.tenant_id,ident))
    row = cur.fetchone()
    if not row or row['deleted_at'] or not isinstance(row['raw'],dict) or row['raw'].get('source')=='connect':
        raise TaskFlowError('kommo_deal_unavailable',404)
    return row, proof, read(cur,binding,'leads',ident)


def move(profile, payload, *, verify_only=False):
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    ident = payload['lead_id']
    fingerprint = hashlib.sha256(json.dumps({'operation':'deal_stage_local',**payload},sort_keys=True).encode()).hexdigest()
    store = TaskCommandStore(tenant, actor, payload['request_id'], fingerprint)
    try:
        store.lock_deal(ident)
        with store.conn.cursor() as cur:
            binding = current_binding(cur,tenant)
            if not binding:
                raise TaskFlowError('board_connection_unavailable',409)
            current, _ = _profiles(cur,tenant,actor)
            source, proof, overlay = locked_snapshot(cur,binding,ident)
            actual = project(source,overlay,proof)
            original = dict(pipeline_id=source['pipeline_id'],stage_id=source['status_id'])
            visible = dict(pipeline_id=actual['pipeline_id'],stage_id=actual['status_id'])
            target = dict(pipeline_id=destination(payload),stage_id=payload['stage_id'])
            allowed_source = stage_choices(current,target=False)
            if original not in allowed_source or visible not in allowed_source or target not in stage_choices(current):
                raise TaskFlowError('kommo_stage_forbidden',403)
            if store.state.get('step')=='done':
                if store.state.get('board_binding') != asdict(binding) or visible!=target:
                    raise TaskFlowError('board_changed_since_confirmation',409)
                return receipt(ident,actual,payload)
            if verify_only:
                raise TaskFlowError('board_not_found',404)
            if (visible != dict(pipeline_id=payload['expected_pipeline_id'],stage_id=payload['expected_status_id'])
                or actual['source_revision'] != payload['source_revision']
                or source['raw'].get('updated_at') != payload['expected_updated_at']
                or (destination(payload)!=payload['expected_pipeline_id'] and payload['stage_id']==142)):
                raise TaskFlowError('kommo_deal_changed',409)
            if visible != target:
                overlay = {**(overlay or {}),**stage_value(current,destination(payload),payload['stage_id'])}
                write(cur,binding,'leads',ident,overlay)
                audit(cur,binding,actor,'kommo_deal_stage_local','kommo_lead',ident,
                      {'from':visible,'to':target,'request_id':payload['request_id'],
                       'account_id':binding.account_id,'connection_generation':binding.connection_generation})
                actual = project(source,overlay,proof)
            result = receipt(ident,actual,payload)
        store.save({'step':'done','board_binding':asdict(binding),'board_operation':'deal_stage_local',
                    'board_payload':payload,'result':result})
        return result
    finally:
        store.close()


def receipt(ident,row,payload):
    return dict(lead_id=str(ident), pipeline_id=row['pipeline_id'], status_id=row['status_id'],
                stage_name=row.get('stage_name',''), updated_at=row['raw']['updated_at'],
                source_revision=row['source_revision'], state='confirmed', request_id=payload['request_id'],
                local_only=True)



def deal_projection(profile, row, *, include_events=False):
    from tenant_platform import _connect
    # The base row has already passed the provider ACL. Do not grant visibility
    # solely because an overlay stage happens to be assigned to this actor.
    with _connect() as conn, conn.cursor() as cur:
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        binding = current_binding(cur,profile['tenant_id'],lock=False)
        if not binding:
            return _offline_feed(cur,profile,row) if include_events else row
        ident=str(row['kommo_lead_id'])
        from tenant_kommo_board_provenance import revisions
        proof=revisions(cur,binding.tenant_id,'leads',[ident],binding,expected_raw={ident:row['raw']}).get(ident)
        overlay=read(cur,binding,'leads',ident) if proof else None
        candidate=project(row,overlay,proof)
        if not TenantPolicy(profile).can_access_kommo_deal(candidate):
            return row
        from tenant_kommo_deal_customer import display
        result=display(binding,ident,proof,profile,row,candidate,overlay)
        policy=TenantPolicy(profile)
        # A visible CRM contact projection for this exact authorized deal. Do
        # not reuse Kommo's reported phone as the linked native client's phone.
        initial_contact=((result.get('form_details') or {}).get('contact_id') or result.get('linked_contact_id'))
        if include_events and proof and initial_contact:
            from tenant_crm_native_access import scoped_sql
            predicate,params=scoped_sql(profile,'customers','view','c')
            cur.execute(f"""SELECT c.id::text,c.display_name,c.phone FROM saas_crm_native_contacts c
              WHERE c.tenant_id=%s::uuid AND c.id::text=%s AND c.archived_at IS NULL AND ({predicate})""",
              [profile['tenant_id'],str(initial_contact),*params])
            preview=cur.fetchone()
            if preview:
                result={**result,'linked_contact_preview':preview}
        if (include_events and proof and policy.action_scope('deals','view') in (None,'all')
                and policy.can_read_kommo_chat(row) and policy.can_read_kommo_chat(candidate)):
            from tenant_sales_deal_events import feed_events
            from tenant_native_task_links import deal_feed_linked_tasks
            from tenant_task_flow import _rows
            tasks={'linked':deal_feed_linked_tasks(cur,profile['tenant_id'],ident,binding=binding)}
            if policy.kommo_task_access():
                imported=_rows(cur,profile,'kommo',deal_filter=ident,limit=201)
                tasks.update(kommo=[{key:item[key] for key in
                    ('id','source','kommo_lead_id','feed_deal_id','text','description','status','due_at','created_at','created_by_name')}
                    for item in imported[:200]],kommo_has_more=len(imported)>200)
            result={**result,'feed_events':feed_events(cur,profile['tenant_id'],'kommo_lead',ident,binding,stage_catalog=policy.deal_board()),'feed_tasks':tasks}
        return result


def _offline_feed(cur, profile, row):
    """Read saved CRM activity under the exact historical Kommo binding."""
    from tenant_crm_relation_contract import ProviderBinding
    from tenant_crm_relation_identity import kommo_connected
    from tenant_kommo_board_provenance import revisions
    from tenant_kommo_local_state import enabled
    from tenant_kommo_native_placement import internal_stage_history_scope, ready
    from tenant_native_task_links import deal_feed_linked_tasks
    from tenant_sales_deal_events import feed_events
    from tenant_task_flow import _rows

    tenant, ident = str(profile['tenant_id']), str(row['kommo_lead_id'])
    policy = TenantPolicy(profile)
    # Reuse the card's exact deal authorization; never revive the provider binding.
    if (not policy.allows_action('deals','view') or not policy.can_read_kommo_chat(row) or not enabled(tenant)
            or kommo_connected(cur,tenant) or not ready(cur)):
        return row
    cur.execute("""SELECT account_id,connection_generation FROM saas_crm_board_provenance
        WHERE tenant_id=%s::uuid AND resource='leads' AND external_id=%s""",(tenant,int(ident)))
    evidence=cur.fetchone()
    if not evidence:
        return row
    binding=ProviderBinding(tenant,'kommo',evidence['account_id'],evidence['connection_generation'])
    proof=revisions(cur,tenant,'leads',[ident],binding,expected_raw={ident:row['raw']}).get(ident)
    if not proof:
        return row
    overlay=read(cur,binding,'leads',ident) or {}
    if not policy.can_read_kommo_chat(project(row,overlay,proof)):
        return row
    from tenant_kommo_deal_customer import offline_people
    people=offline_people(cur,profile,row,binding,proof,overlay)
    notes=[]
    overrides=overlay.get('crm_note_overrides') or {}
    for channel in ('crm_notes','crm_note_overrides','crm_imported_notes'):
        for key,item in (overlay.get(channel) or {}).items():
            if not isinstance(item,dict) or (channel=='crm_imported_notes' and key in overrides):
                continue
            if not item.get('deleted') and isinstance(item.get('text'),str) and item.get('id'):
                notes.append({'id':str(item['id']),'text':item['text'][:10000],
                              'created_at':item.get('created_at'),'editable':False,
                              **({'created_by':item.get('created_by'),'imported_from':'kommo'}
                                 if channel=='crm_imported_notes' else {})})
    linked=deal_feed_linked_tasks(cur,tenant,ident,binding=binding)
    imported=_rows(cur,profile,'kommo',deal_filter=ident,limit=201,historical_binding=binding,retained_deal_feed=True)
    tasks={'linked':linked,'kommo':[{key:item[key] for key in
        ('id','source','kommo_lead_id','feed_deal_id','text','description','status','due_at','created_at','created_by_name')}
        for item in imported[:200]],'kommo_has_more':len(imported)>200}
    task_create={}
    if policy.allows_action('tasks','create') and policy.action_scope('deals','view') in (None,'all'):
        from tenant_deal_feed_tasks import retained_task_revision
        task_create={'feed_task_create_revision':retained_task_revision(
            binding,ident,project(row,overlay,proof)['source_revision'])}
    return {**row,**({'offline_people':people} if people else {}),**task_create,'feed_saved_notes':notes,'feed_tasks':tasks,
        'feed_events':feed_events(cur,tenant,'kommo_lead',ident,binding,stage_catalog=policy.deal_board(),
                                   placement_pipeline_ids=internal_stage_history_scope(profile))}




def _retained_linked_contact_phones(cur, profile, rows, expected):
    """Use the exact retained deal relation and the card's existing rights."""
    from tenant_crm_native_access import scoped_sql
    from tenant_crm_relation_contract import ProviderBinding
    from tenant_crm_relation_identity import kommo_connected
    from tenant_kommo_board_provenance import digest
    from tenant_kommo_deal_customer import _retained_contact_account, can_edit_offline
    from tenant_kommo_native_placement import ready

    tenant = str(profile['tenant_id'])
    if (not TenantPolicy(profile).allows_action('customers', 'view')
            or kommo_connected(cur, tenant) or not ready(cur)):
        return rows
    predicate, params = scoped_sql(profile, 'customers', 'view', 'c')
    cur.execute(f"""SELECT b.external_id::text AS lead_id, b.account_id, b.connection_generation,
        b.raw_digest, b.source_revision, d.raw, l.value, COALESCE(c.phone, '') AS phone
      FROM saas_crm_board_provenance b
      JOIN saas_crm_deals d ON d.tenant_id=b.tenant_id AND d.kommo_lead_id=b.external_id
         AND d.deleted_at IS NULL
      JOIN saas_crm_kommo_local_state l ON l.tenant_id=b.tenant_id AND l.resource=b.resource
         AND l.external_id=b.external_id AND l.account_id=b.account_id
         AND l.connection_generation=b.connection_generation
      LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=b.tenant_id AND c.archived_at IS NULL
         AND c.id::text=l.value->'deal_fields'->>'contact_id' AND ({predicate})
      WHERE b.tenant_id=%s::uuid AND b.resource='leads' AND b.external_id=ANY(%s::bigint[])
         AND (l.value->'deal_fields') ? 'contact_id'""",
        [*params, tenant, [int(ident) for ident in expected]])
    candidates = {item['lead_id']: item for item in cur.fetchall()}
    accounts, result = {}, []
    for row in rows:
        ident = str(row.get('kommo_lead_id'))
        item = candidates.get(ident)
        if not item or expected[ident].get('source') == 'connect':
            result.append(row)
            continue
        try:
            binding = ProviderBinding(tenant, 'kommo', item['account_id'], item['connection_generation'])
        except ValueError:
            result.append(row)
            continue
        proof = item['source_revision']
        if (expected[ident] != item['raw'] or item['raw_digest'] != digest(expected[ident])
                or proof != digest({'binding': vars(binding), 'resource': 'leads',
                                    'id': ident, 'raw': item['raw_digest']})
                or not can_edit_offline(profile, row, project(row, item['value'], proof))):
            result.append(row)
            continue
        if binding.account_id not in accounts:
            accounts[binding.account_id] = _retained_contact_account(cur, binding)
        if not accounts[binding.account_id]:
            result.append(row)
            continue
        phone = item['phone']
        result.append({**row, 'contact_phone': phone, 'phone': phone})
    return result


def project_linked_contacts(profile, rows):
    """Batch only explicit, proven Kommo-to-CRM contacts on the authorized page."""
    from tenant_crm_native_access import scoped_sql
    from tenant_crm_relation_identity import lock_read_binding
    from tenant_kommo_board_provenance import revisions
    from tenant_kommo_local_state import enabled, join
    from tenant_platform_core import _connect
    tenant, actor = str(profile['tenant_id']), int(profile['telegram_id'])
    if not rows or not enabled(tenant):
        return rows
    expected={str(row['kommo_lead_id']):row['raw'] for row in rows
              if row.get('kommo_lead_id') and isinstance(row.get('raw'),dict)}
    if not expected:
        return rows
    with _connect() as conn,conn.cursor() as cur:
        binding=lock_read_binding(cur,tenant)
        try:
            fresh,_=_profiles(cur,tenant,actor)
        except TaskFlowError as error:
            if error.status != 403:
                raise
            return rows
        if not binding:
            return _retained_linked_contact_phones(cur,fresh,rows,expected)
        predicate,params=scoped_sql(fresh,'customers','view','c')
        proof=revisions(cur,tenant,'leads',list(expected),binding,expected_raw=expected)
        if not proof:
            return rows
        overlay,bind=join('leads',binding,'d')
        cur.execute(f"""SELECT d.kommo_lead_id::text AS id,c.id::text AS contact_id,c.display_name,c.phone
          FROM saas_crm_deals d {overlay}
          LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=d.tenant_id AND c.archived_at IS NULL
            AND c.id::text=local_kommo.value->'deal_fields'->>'contact_id' AND ({predicate})
          WHERE d.tenant_id=%s::uuid AND d.kommo_lead_id=ANY(%s::bigint[])
            AND d.deleted_at IS NULL AND (local_kommo.value->'deal_fields') ? 'contact_id'""",
          [*bind,*params,tenant,[int(ident) for ident in proof]])
        linked={item['id']:item for item in cur.fetchall()}
        if current_binding(cur,tenant,lock=False)!=binding:
            return rows
        return [{**row,'linked_contact_id':item['contact_id'],'contact_name':item['display_name'] or '',
                 'contact_phone':item['phone'] or '', 'phone':item['phone'] or ''}
                if (item:=linked.get(str(row.get('kommo_lead_id')))) is not None else row for row in rows]
