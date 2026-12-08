"""Exact, receipt-bound CRM-only hard purge of a hidden Kommo pipeline."""
import argparse
from collections import Counter
import hashlib
import json
import os
import re
import stat
import unicodedata
from uuid import UUID, uuid4
from pathlib import Path

import psycopg
from psycopg import sql
from psycopg.rows import dict_row


def norm(text):
    return unicodedata.normalize('NFC', str(text)).strip().casefold()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(',', ':'), default=str).encode()).hexdigest()


def preflight(conn, tenant, actor, account, pipeline, expected_name,
              *, expected_deals, expected_tasks, expected_open, check_overlap=None, receipt_factory=None):
    def rows(statement, *params):
        return conn.execute(statement, params).fetchall()

    if not rows("""SELECT 1 FROM saas_tenants t JOIN saas_tenant_members m
        ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
        WHERE t.id=%s::uuid AND t.status='active' AND t.owner_telegram_id=%s
        AND m.role='owner' AND m.active""", tenant, actor):
        raise ValueError('owner_not_verified')
    catalog = rows("""SELECT original_catalog,overrides FROM saas_crm_kommo_board_catalog
        WHERE tenant_id=%s::uuid AND account_id=%s""", tenant, account)
    if len(catalog) != 1:
        raise ValueError('provider_catalog_not_verified')
    matches = [key for key, value in catalog[0]['original_catalog'].items()
               if isinstance(value, dict) and norm(value.get('name')) == norm(expected_name)]
    if matches != [pipeline]:
        raise ValueError('provider_pipeline_not_verified')
    settings = rows("""SELECT pipeline_id,name,active FROM saas_tenant_pipelines
        WHERE tenant_id=%s::uuid AND pipeline_id=%s""", tenant, pipeline)
    if (len(settings) != 1 or settings[0]['active']
            or norm(settings[0]['name']) != norm(expected_name)):
        raise ValueError('provider_pipeline_not_inactive')
    live = rows("""SELECT provider,account_domain,connected_at FROM saas_tenant_integrations
        WHERE tenant_id=%s::uuid AND status='connected' AND provider IN ('kommo','kommo_manual')
        ORDER BY provider""", tenant)
    if any(row['account_domain'] != account or not row['connected_at'] for row in live):
        raise ValueError('live_account_not_verified')
    deals = rows("""SELECT d.kommo_lead_id AS id,d.deleted_at,d.crm_archived_account,d.raw,to_jsonb(d) AS snapshot,
               b.account_id,b.connection_generation,b.source_revision,b.raw_digest
        FROM saas_crm_deals d LEFT JOIN saas_crm_board_provenance b ON b.tenant_id=d.tenant_id
             AND b.resource='leads' AND b.external_id=d.kommo_lead_id
        WHERE d.tenant_id=%s::uuid AND d.pipeline_id=%s::bigint ORDER BY d.kommo_lead_id
        LIMIT %s""", tenant, pipeline, expected_deals+1)
    if len(deals) != expected_deals:
        raise ValueError('deal_count_changed')
    for d in deals:
        if (d['deleted_at'] is not None or d['crm_archived_account'] is not None
                or d['account_id'] != account or not d['connection_generation']
                or not d['source_revision'] or not isinstance(d['raw'], dict)
                or d['raw'].get('source') == 'connect' or digest(d['raw']) != d['raw_digest']):
            raise ValueError('deal_not_verified')
    ids = [d['id'] for d in deals]
    tasks = rows("""SELECT k.kommo_task_id AS id,k.kommo_lead_id AS deal_id,k.completed,k.raw,to_jsonb(k) AS snapshot,
               b.account_id,b.connection_generation,b.source_revision,b.raw_digest
        FROM saas_crm_tasks k LEFT JOIN saas_crm_board_provenance b ON b.tenant_id=k.tenant_id
             AND b.resource='tasks' AND b.external_id=k.kommo_task_id
        WHERE k.tenant_id=%s::uuid AND k.kommo_lead_id=ANY(%s::bigint[])
        ORDER BY k.kommo_task_id LIMIT %s""", tenant, ids, expected_tasks+1)
    if len(tasks)>expected_tasks or (not check_overlap and len(tasks)!=expected_tasks) or sum(not k['completed'] for k in tasks)!=expected_open:
        raise ValueError('task_count_changed')
    for k in tasks:
        if (k['account_id'] != account or not k['connection_generation']
                or not k['source_revision'] or not isinstance(k['raw'], dict)
                or digest(k['raw']) != k['raw_digest']):
            raise ValueError('task_not_verified')
    lead_digest=digest(deals)
    overlap=check_overlap(lead_digest,deals,tasks) if check_overlap else 0
    if len(tasks)+overlap!=expected_tasks:
        raise ValueError('task_overlap_changed')
    owned = [k['id'] for k in tasks]
    messages=message_snapshot(conn,tenant,ids)
    message_leads={m['kommo_lead_id'] for m in messages}
    histories=[(d['id'],d['source_revision']) for d in deals if d['id'] in message_leads]
    blockers = Counter()
    refs = rows("""SELECT c.table_name,c.column_name FROM information_schema.columns c
        JOIN information_schema.columns scope ON scope.table_schema=c.table_schema
         AND scope.table_name=c.table_name AND scope.column_name='tenant_id'
        WHERE c.table_schema='public' AND left(c.table_name,5)='saas_'
        AND c.column_name IN ('lead_id','kommo_lead_id','kommo_task_id')
        AND c.table_name NOT IN ('saas_crm_deals','saas_crm_tasks')
        ORDER BY c.table_name,c.column_name""")
    for ref in refs:
        table, col = ref['table_name'], ref['column_name']
        n = rows(sql.SQL("""SELECT count(*) n FROM {} WHERE tenant_id=%s::uuid
          AND {}::text=ANY(%s::text[])""").format(sql.Identifier('public',table),sql.Identifier(col)),
          tenant,list(map(str,owned if col=='kommo_task_id' else ids)))[0]['n']
        if n and (table,col)!=('saas_crm_messages','kommo_lead_id'):
            blockers[table+'.'+col] += n
    cases = rows("""SELECT count(*) n FROM saas_support_tickets WHERE tenant_id=%s::uuid
        AND deal_origin->>'source'='kommo' AND deal_origin->>'id'=ANY(%s::text[])""",
        tenant,list(map(str,ids)))[0]['n']
    if cases:
        blockers['saas_support_tickets.deal_origin'] = cases
    for table, source, column, keys in (
            ('saas_crm_task_deal_bindings','deal_source','deal_ref',ids),
            ('saas_crm_task_deal_bindings','task_source','task_ref',owned),
            ('saas_crm_task_customer_overrides','source','task_ref',owned),
            ('saas_crm_composed_deal_routes','deal_source','deal_id',ids)):
        n = rows(sql.SQL("""SELECT count(*) n FROM {} WHERE tenant_id=%s::uuid AND {}='kommo'
            AND {}=ANY(%s::text[])""").format(sql.Identifier(table),sql.Identifier(source),
            sql.Identifier(column)),tenant,list(map(str,keys)))[0]['n']
        if n:
            blockers[table+'.'+column] = n
    if any((m.get('channel') or '').startswith('connect:') for m in messages):
        blockers['non_legacy_messages']=1
    for table in ('saas_crm_entity_links','saas_crm_relation_identities'):
        matches=rows(sql.SQL("""SELECT count(*) n FROM {} WHERE tenant_id=%s::uuid AND provider='kommo'
          AND ((entity_type='deal' AND external_id=ANY(%s::text[])) OR
               (entity_type='task' AND external_id=ANY(%s::text[])))""").format(sql.Identifier(table)),
             tenant,list(map(str,ids)),list(map(str,owned)))[0]['n']
        if matches: blockers[table]=matches
    # Past commands may contain task payloads; in-flight ones may still
    # attempt provider writes. The pipeline purge owns neither class.
    commands=rows("""SELECT count(*) n FROM saas_task_commands WHERE tenant_id=%s::uuid AND (
        state->>'task_id'=ANY(%s::text[]) OR state->'result'->>'task_id'=ANY(%s::text[])
        OR state->'board_payload'->>'task_id'=ANY(%s::text[])
        OR state->'board_payload'->>'lead_id'=ANY(%s::text[]))""",
        tenant,list(map(str,owned)),list(map(str,owned)),list(map(str,owned)),list(map(str,ids)))[0]['n']
    if commands: blockers['saas_task_commands']=commands
    local = rows("""SELECT resource,external_id,account_id,connection_generation,value
        FROM saas_crm_kommo_local_state WHERE tenant_id=%s::uuid AND (
          (resource='leads' AND external_id=ANY(%s::bigint[]))
          OR (resource='tasks' AND external_id=ANY(%s::bigint[])))
        ORDER BY resource,external_id,account_id,connection_generation""",tenant,ids,owned)
    if local:
        blockers['saas_crm_kommo_local_state'] = len(local)

    fks = rows("""SELECT c.conrelid::regclass::text relation,pg_get_constraintdef(c.oid) definition
        FROM pg_constraint c WHERE c.contype='f'
        AND c.confrelid IN ('saas_crm_deals'::regclass,'saas_crm_tasks'::regclass)
        ORDER BY 1,2""")
    if fks:
        blockers['foreign_keys_require_review'] = len(fks)
    message_digest=digest(messages)
    proof={'lead_digest':lead_digest,'task_digest':digest(tasks),'message_digest':message_digest,
           'tenant':tenant,'owner':actor,'pipeline':pipeline,'account':account,'live':live,
           'catalog':catalog,'settings':settings,'references':dict(blockers),'fks':fks,'overlap':overlap}
    return {'deals':deals,'tasks':tasks,'histories':histories,'message_count':len(messages),
            'message_digest':message_digest,'overlap':overlap,'open_count':expected_open,
            'blockers':dict(sorted(blockers.items())),'fingerprint':digest(proof),
            'receipt':receipt_factory(lead_digest,deals,tasks) if receipt_factory else None}


def message_snapshot(conn,tenant,ids):
    return [
        row['snapshot'] for row in conn.execute("""SELECT to_jsonb(m) AS snapshot FROM saas_crm_messages m
        WHERE tenant_id=%s::uuid AND kommo_lead_id=ANY(%s::bigint[]) ORDER BY id""",
        (tenant,ids)).fetchall()]


def public(plan):
    return {'deal_count':len(plan['deals']),'task_count':len(plan['tasks']),
            'open_task_count':plan['open_count'],'already_purged_completed':plan['overlap'],
            'retained_threads':len(plan['histories']),'retained_messages':plan['message_count'],
            'blockers':plan['blockers'],'fingerprint':plan['fingerprint']}


def prepare(conn, tenant, actor, account, pipeline, expected_name, expected, *,
            receipt=None, key=None):
    from tenant_kommo_pipeline_purge_receipt import make, validate
    def lookup(markers):
        from tenant_task_purge_marker import marker as task_marker
        # A live task reparented outside this pipeline is not a prior purge.
        candidates=conn.execute("""SELECT k.kommo_task_id,b.account_id,b.raw_digest,k.raw
            FROM saas_crm_tasks k LEFT JOIN saas_crm_board_provenance b
              ON b.tenant_id=k.tenant_id AND b.resource='tasks' AND b.external_id=k.kommo_task_id
            WHERE k.tenant_id=%s::uuid""",(tenant,)).fetchall()
        for row in candidates:
            hashed=task_marker(tenant,account,row['kommo_task_id'])[1]
            if hashed in markers and (not row['account_id'] or row['account_id']==account
                    or not isinstance(row['raw'],dict) or digest(row['raw'])!=row['raw_digest']):
                raise ValueError('receipt_overlap_row_still_present')
        found=conn.execute("""SELECT account_task_digest FROM saas_crm_task_purge_markers
            WHERE tenant_id=%s::uuid AND account_task_digest=ANY(%s::text[])""",
            (tenant,sorted(markers))).fetchall()
        return {row['account_task_digest'] for row in found}
    return preflight(conn,tenant,actor,account,pipeline,expected_name,
        expected_deals=expected[0],expected_tasks=expected[1],expected_open=expected[2],
        check_overlap=(lambda ld,ds,ts: validate(key,receipt,tenant,actor,account,pipeline,
            ld,ds,ts,expected_total=expected[1],expected_open=expected[2],marker_exists=lookup))
            if receipt else None,
        receipt_factory=(lambda ld,ds,ts: make(key,tenant,actor,account,pipeline,ld,ds,ts))
            if key and not receipt else None)


def _snapshot_locks(conn, tenant):
    # Every provider writer and every purge takes this fence first. Other CRM
    # writers need not know of it, so freeze the dependency tables briefly.
    if not conn.execute('SELECT id FROM saas_tenants WHERE id=%s::uuid FOR UPDATE',(tenant,)).fetchone():
        raise ValueError('tenant_not_verified')
    names=conn.execute("""SELECT DISTINCT c.table_name FROM information_schema.columns c
         JOIN information_schema.tables t USING(table_schema,table_name)
         WHERE c.table_schema='public' AND t.table_type='BASE TABLE'
         AND left(c.table_name,5)='saas_' AND c.column_name IN
         ('lead_id','kommo_lead_id','kommo_task_id','deal_ref','task_ref','deal_origin')""").fetchall()
    tables={r['table_name'] for r in names} | {'saas_crm_board_provenance',
        'saas_crm_kommo_board_catalog','saas_crm_kommo_local_state','saas_tenant_pipelines',
        'saas_tenant_integrations','saas_crm_relation_identities','saas_crm_entity_links',
        'saas_crm_retained_kommo_chat_scope','saas_crm_lead_purge_markers','saas_crm_task_purge_markers',
        'saas_task_commands'}
    conn.execute(sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(sql.SQL(', ').join(
        sql.Identifier('public',name) for name in sorted(tables))))


def apply(conn, tenant, actor, account, pipeline, name, expected, *, prior, receipt, key,
          expected_histories=5, expected_messages=39):
    from tenant_retained_kommo_chat_scope import capture, enabled
    from tenant_lead_purge_marker import marker as lead_marker
    from tenant_task_purge_marker import marker as task_marker
    if (not enabled(tenant) or os.getenv('CRM_HIDDEN_PIPELINE_PURGE_TENANT','')!=tenant
            or not re.fullmatch(r'[0-9a-f]{64}',prior) or not receipt):
        raise ValueError('apply_scope_not_enabled')
    _snapshot_locks(conn,tenant)
    plan=prepare(conn,tenant,actor,account,pipeline,name,expected,receipt=receipt,key=key)
    if plan['fingerprint']!=prior:
        raise ValueError('preview_changed')
    if plan['overlap']!=expected[1]-expected[2]:
        raise ValueError('completed_purge_must_run_first')
    if plan['blockers'] or len(plan['histories'])!=expected_histories or plan['message_count']!=expected_messages:
        raise ValueError('dependency_conflict')
    for lead,rev in plan['histories']:
        with conn.cursor() as cur: capture(cur,tenant,actor,lead=lead,account=account,revision=rev)
    for typ,records,marker in [('lead',plan['deals'],lead_marker),('task',plan['tasks'],task_marker)]:
        with conn.cursor() as cur:
            cur.executemany(sql.SQL("INSERT INTO {} VALUES (%s::uuid,%s,%s) ON CONFLICT DO NOTHING").format(
                sql.Identifier('saas_crm_'+typ+'_purge_markers')),
                [(tenant,*marker(tenant,account,r['id'])) for r in records])
    for board_resource,cache,field,records in (
            ('tasks','saas_crm_tasks','kommo_task_id',plan['tasks']),
            ('leads','saas_crm_deals','kommo_lead_id',plan['deals'])):
        ids=[r['id'] for r in records]
        proof_rows=conn.execute("""DELETE FROM saas_crm_board_provenance WHERE tenant_id=%s::uuid
            AND resource=%s AND account_id=%s AND external_id=ANY(%s::bigint[]) RETURNING external_id""",
            (tenant,board_resource,account,ids)).fetchall()
        removed=conn.execute(sql.SQL("""DELETE FROM {} WHERE tenant_id=%s::uuid AND {}=ANY(%s::bigint[])
           RETURNING {} AS id""").format(sql.Identifier(cache),sql.Identifier(field),sql.Identifier(field)),
           (tenant,ids)).fetchall()
        if sorted(ids)!=sorted(r['id'] for r in removed) or sorted(ids)!=sorted(r['external_id'] for r in proof_rows):
            raise ValueError('exact_delete_mismatch')
        if conn.execute(sql.SQL("SELECT 1 FROM {} WHERE tenant_id=%s::uuid AND {}=ANY(%s::bigint[]) LIMIT 1")
                       .format(sql.Identifier(cache),sql.Identifier(field)),(tenant,ids)).fetchone():
            raise ValueError('purged_cache_still_present')
    current=message_snapshot(conn,tenant,[d['id'] for d in plan['deals']])
    if digest(current)!=plan['message_digest']:
        raise ValueError('retained_messages_changed')
    routes=conn.execute("""SELECT lead_id,source_revision FROM saas_crm_retained_kommo_chat_scope
        WHERE tenant_id=%s::uuid AND account_domain=%s AND lead_id=ANY(%s::bigint[])
        ORDER BY lead_id""",(tenant,account,[lead for lead,_ in plan['histories']])).fetchall()
    if [(r['lead_id'],r['source_revision']) for r in routes]!=plan['histories']:
        raise ValueError('retained_route_mismatch')
    counts=public(plan)
    conn.execute("""INSERT INTO saas_tenant_audit_events
       (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
       VALUES (%s,%s::uuid,%s,'kommo_hidden_pipeline_purged_in_crm','purge_batch',%s,%s::jsonb)""",
       (uuid4(),tenant,actor,prior,json.dumps(counts)))
    return {**counts,'status':'purged'}


PIPELINE_NAME = 'Sövdələşmələr'
EXPECTED_PIPELINE = (5790,1218,55)


def read_receipt(path):
    descriptor=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0)|getattr(os,'O_BINARY',0))
    with os.fdopen(descriptor,'rb') as stream:
        meta=os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or (os.name=='posix' and (
                meta.st_uid!=os.geteuid() or meta.st_mode & 0o077)):
            raise ValueError('receipt_file_not_private')
        raw=stream.read(1_000_001)
    if len(raw)>1_000_000:
        raise ValueError('receipt_too_large')
    return json.loads(raw)


def require_before_completed_purge(cur,tenant,actor,account,completed_rows):
    """Interlock for integrated release: prove untouched original overlap first.

    Caller holds tenant fence and the completed-candidate locks. No browser
    parameters, raw payload, or receipt credentials leave this worker.
    """
    pipeline=os.environ.get('CRM_HIDDEN_PIPELINE_PURGE_PIPELINE_ID','')
    path=os.environ.get('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_FILE','')
    key=os.environ.get('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_KEY','')
    if (not path or not account or not re.fullmatch(r'[1-9][0-9]{0,17}',pipeline)):
        raise ValueError('pipeline_receipt_configuration_missing')

    class CursorReader:
        def execute(self,statement,params=()):
            cur.execute(statement.as_string() if isinstance(statement,sql.Composable) else statement,params)
            return cur

    plan=prepare(CursorReader(),tenant,actor,account,pipeline,PIPELINE_NAME,EXPECTED_PIPELINE,
                 receipt=read_receipt(path),key=key)
    if plan['overlap'] or len(plan['tasks'])!=EXPECTED_PIPELINE[1]:
        raise ValueError('pipeline_receipt_no_longer_full')
    completed={(int(row['task_id']),row['source_revision']) for row in completed_rows}
    overlap={(row['id'],row['source_revision']) for row in plan['tasks'] if row['completed']}
    if len(overlap)!=EXPECTED_PIPELINE[1]-EXPECTED_PIPELINE[2] or not overlap<=completed:
        raise ValueError('pipeline_completed_overlap_changed')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tenant',type=UUID,required=True)
    parser.add_argument('--actor',type=int,required=True)
    parser.add_argument('--account',required=True)
    parser.add_argument('--pipeline',required=True)
    parser.add_argument('--name',required=True)
    parser.add_argument('--mode',choices=('receipt','preview','apply'),default='preview')
    parser.add_argument('--receipt-file',type=Path)
    parser.add_argument('--confirm',default='')
    args=parser.parse_args()
    if (args.actor<=0 or not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}\.kommo\.com',args.account)
            or not re.fullmatch(r'[1-9][0-9]{0,17}',args.pipeline) or norm(args.name)!=norm(PIPELINE_NAME)
            or (args.mode in ('receipt','apply') and not args.receipt_file)):
        parser.error('invalid_scope')
    tenant=str(args.tenant)
    key=os.getenv('CRM_HIDDEN_PIPELINE_PURGE_RECEIPT_KEY')
    expected=EXPECTED_PIPELINE
    try:
        receipt=None
        if args.receipt_file and args.mode!='receipt':
            receipt=read_receipt(args.receipt_file)
        options='-c lock_timeout=2000 -c statement_timeout=15000'
        if args.mode!='apply':
            options+=' -c default_transaction_read_only=on'
        with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=3,row_factory=dict_row,options=options) as conn:
            if args.mode=='apply':
                output=apply(conn,tenant,args.actor,args.account,args.pipeline,args.name,expected,
                    prior=args.confirm,receipt=receipt,key=key)
            else:
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
                plan=prepare(conn,tenant,args.actor,args.account,args.pipeline,args.name,expected,
                    receipt=receipt,key=key if args.mode=='receipt' or receipt else None)
                output=public(plan)
                if args.mode=='receipt':
                    if not plan.get('receipt'):
                        raise ValueError('receipt_key_unavailable')
                    # Exclusive file creation, unpublished. No IDs/content or
                    # private receipt data in stdout.
                    descriptor=os.open(args.receipt_file,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
                    with os.fdopen(descriptor,'w',encoding='utf-8') as stream:
                        json.dump(plan['receipt'],stream,separators=(',',':'))
                output['status']='blocked' if plan['blockers'] else 'preflight_only'
        print(json.dumps(output,sort_keys=True))
        return 2 if output['status']=='blocked' else 0
    except Exception:
        print(json.dumps({'status':'blocked','reason':'purge_preflight_or_apply_unconfirmed'}))
        return 2


if __name__=='__main__':
    raise SystemExit(main())
