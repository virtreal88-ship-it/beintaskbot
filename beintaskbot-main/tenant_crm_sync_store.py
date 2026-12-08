"""Durable CRM read-job queue and atomic snapshot/page checkpoints."""
import json
import uuid
import time

from tenant_platform import _connect, TenantPlatformError
from tenant_crm_snapshots import deal_rows, task_rows
from tenant_crm_sync_schema import ensure_sync_schema
from tenant_crm_sync_windows import choose_window


def _kommo_connections(cur, tenant_id: str, *, lock: bool = False) -> dict:
    """Read both tenant-local connection rows in the same OAuth-first order used by credentials."""
    sql = '''SELECT provider,status,account_domain,connected_at FROM saas_tenant_integrations
        WHERE tenant_id=%s::uuid AND provider IN ('kommo','kommo_manual')
        ORDER BY CASE WHEN provider='kommo' THEN 0 ELSE 1 END'''
    if lock:
        # Lock inactive OAuth state too: it may become the selected credential
        # while this page is being committed.
        sql += ' FOR SHARE'
    cur.execute(sql, (tenant_id,))
    return {str(row['provider']): row for row in cur.fetchall()}


def _selected_kommo_connection(rows: dict) -> dict | None:
    oauth = rows.get('kommo')
    manual = rows.get('kommo_manual')
    if oauth and oauth.get('status') == 'connected':
        return oauth
    if manual and manual.get('status') == 'connected':
        return manual
    return None


def _connection_identity(row: dict | None) -> str:
    if not row or not row.get('account_domain'):
        return ''
    # Preserve existing OAuth job identities so deployment does not invalidate
    # in-flight OAuth pages. Manual jobs include their provider explicitly.
    prefix = 'manual:' if row.get('provider') == 'kommo_manual' else ''
    return prefix + str(row['account_domain']) + ':' + str(row['connected_at'])


def connection_id(cur, tenant_id: str, *, lock: bool = False) -> str:
    return _connection_identity(_selected_kommo_connection(_kommo_connections(cur, tenant_id, lock=lock)))


def public_job(row: dict) -> dict:
    return {key: value.isoformat() if hasattr(value, 'isoformat') else value
            for key, value in row.items() if key in {
                'resource', 'status', 'pages_done', 'started_at', 'updated_at', 'finished_at'}}


def enqueue(tenant_id: str, resource: str, *, force_full: bool = False) -> dict:
    if resource not in {'leads', 'tasks', 'contacts'}:
        raise ValueError('Invalid CRM resource')
    with _connect() as conn:
        ensure_sync_schema(conn)
        with conn.cursor() as cur:
            # Serializes concurrent first insert / restart, not provider calls.
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
                        ('crm-enqueue:' + tenant_id + ':' + resource,))
            current_connection = connection_id(cur, tenant_id)
            if not current_connection:
                raise TenantPlatformError('Kommo qoşulmayıb. İnteqrasiyanı yoxlayın.')
            cur.execute('SELECT * FROM saas_crm_sync_jobs WHERE tenant_id=%s::uuid AND resource=%s FOR UPDATE',
                        (tenant_id, resource))
            row = cur.fetchone()
            if row and row['connection_id'] == current_connection and row['status'] in {'queued', 'running'}:
                return public_job(row)
            if not force_full and row and row['connection_id'] == current_connection and row['status'] == 'failed':
                cur.execute('''UPDATE saas_crm_sync_jobs SET status='queued', attempts=0,
                    next_attempt_at=now(),updated_at=now(),finished_at=NULL
                    WHERE tenant_id=%s::uuid AND resource=%s RETURNING *''', (tenant_id, resource))
            else:
                prior = row if row and row['connection_id'] == current_connection else None
                window = choose_window(prior, int(time.time()), force_full=force_full)
                cur.execute('''INSERT INTO saas_crm_sync_jobs
                    (tenant_id,resource,run_id,connection_id,status,window_from,window_to,watermark,last_full_sync)
                    VALUES (%s::uuid,%s,%s::uuid,%s,'queued',%s,%s,%s,%s)
                    ON CONFLICT (tenant_id,resource) DO UPDATE SET run_id=EXCLUDED.run_id,
                    connection_id=EXCLUDED.connection_id,status='queued',phase='active',next_page=1,last_record_id=0,pages_done=0,
                    window_from=EXCLUDED.window_from,window_to=EXCLUDED.window_to,watermark=EXCLUDED.watermark,
                    last_full_sync=EXCLUDED.last_full_sync,
                    records_saved=0,attempts=0,next_attempt_at=now(),started_at=now(),updated_at=now(),finished_at=NULL
                    RETURNING *''', (tenant_id, resource, str(uuid.uuid4()), current_connection, *window))
            result = public_job(cur.fetchone())
        conn.commit()
    return result


def enqueue_enabled_imports() -> int:
    """Queue opted-in Kommo deltas only; first window starts at opt-in time."""
    queued=0
    with _connect() as conn:
        ensure_sync_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''SELECT s.tenant_id,s.entity_type,s.enabled_since,i.account_domain,i.connected_at
              FROM saas_crm_provider_settings s JOIN saas_tenant_integrations i USING(tenant_id)
              WHERE s.provider='kommo' AND s.sync_direction IN ('from_external','bidirectional')
                AND s.enabled_since IS NOT NULL AND i.provider='kommo' AND i.status='connected'
                AND s.entity_type IN ('contact','deal') ORDER BY s.tenant_id,s.entity_type''')
            for p in cur.fetchall():
                tenant=str(p['tenant_id']);resource='contacts' if p['entity_type']=='contact' else 'leads'
                connection=str(p['account_domain'])+':'+str(p['connected_at'])
                cur.execute('SELECT * FROM saas_crm_sync_jobs WHERE tenant_id=%s::uuid AND resource=%s FOR UPDATE',(tenant,resource));old=cur.fetchone()
                if old and old['status'] in {'queued','running'} and old['connection_id']==connection:continue
                since=int(p['enabled_since'].timestamp());end=int(time.time())-30
                previous=int(old.get('watermark') or 0) if old and old['connection_id']==connection else 0
                start=max(0,(previous or since)-300)
                cur.execute('''INSERT INTO saas_crm_sync_jobs(tenant_id,resource,run_id,connection_id,status,window_from,window_to,watermark,last_full_sync)
                  VALUES(%s::uuid,%s,%s::uuid,%s,'queued',%s,%s,%s,%s)
                  ON CONFLICT(tenant_id,resource) DO UPDATE SET run_id=EXCLUDED.run_id,connection_id=EXCLUDED.connection_id,
                    status='queued',phase='active',next_page=1,last_record_id=0,window_from=EXCLUDED.window_from,
                    window_to=EXCLUDED.window_to,watermark=EXCLUDED.watermark,last_full_sync=EXCLUDED.last_full_sync,
                    records_saved=0,attempts=0,next_attempt_at=now(),started_at=now(),updated_at=now(),finished_at=NULL''',
                  (tenant,resource,str(uuid.uuid4()),connection,start,end,previous or start,end));queued+=1
        conn.commit()
    return queued


def sync_status(tenant_id: str, resources: list[str]) -> list[dict]:
    with _connect() as conn:
        ensure_sync_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''SELECT resource,status,pages_done,started_at,updated_at,finished_at
                FROM saas_crm_sync_jobs WHERE tenant_id=%s::uuid AND resource=ANY(%s) ORDER BY resource''',
                (tenant_id, resources))
            return [public_job(row) for row in cur.fetchall()]


class SyncPageStore:
    """One page under a session lock; snapshot and cursor commit together.

    No lease stealing: a live slow process retains its lock. Process death
    closes the connection and the same page can be safely reread.
    """
    def __init__(self, conn, row: dict):
        self.conn, self.row = conn, row

    @classmethod
    def claim(cls):
        conn = _connect(connect_timeout=3, application_name='crm-sync',
                        options='-c lock_timeout=2000 -c statement_timeout=30000')
        try:
            ensure_sync_schema(conn)
            with conn.cursor() as cur:
                cur.execute('''SELECT * FROM saas_crm_sync_jobs
                    WHERE status IN ('queued','running') AND next_attempt_at<=now()
                    ORDER BY updated_at,tenant_id,resource LIMIT 20''')
                candidates = cur.fetchall()
                for candidate in candidates:
                    key = (str(candidate['tenant_id']), candidate['resource'])
                    lock = 'crm-sync:' + ':'.join(key)
                    cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s,0)) AS locked', (lock,))
                    if not cur.fetchone()['locked']:
                        continue
                    cur.execute('''SELECT *, clock_timestamp() AS page_started_at FROM saas_crm_sync_jobs
                        WHERE tenant_id=%s::uuid AND resource=%s
                        AND status IN ('queued','running') AND next_attempt_at<=now() FOR UPDATE''', key)
                    row = cur.fetchone()
                    if not row:
                        cur.execute('SELECT pg_advisory_unlock(hashtextextended(%s,0))', (lock,))
                        continue
                    cur.execute('''UPDATE saas_crm_sync_jobs SET status='running',updated_at=now()
                        WHERE tenant_id=%s::uuid AND resource=%s''', key)
                    conn.commit()
                    return cls(conn, row)
            conn.commit()
            conn.close()
            return None
        except BaseException:
            conn.close()
            raise

    def connection_is_current(self) -> bool:
        with self.conn.cursor() as cur:
            matches = connection_id(cur, str(self.row['tenant_id'])) == self.row['connection_id']
        self.conn.commit()
        return matches

    def save_page(self, snapshots: list[dict], *, done: bool, observation=None, pipeline_catalog=None) -> None:
        tenant, resource = str(self.row['tenant_id']), self.row['resource']
        deleted = resource == 'leads' and self.row.get('phase') == 'deleted'
        rows = ([(tenant, int(item['kommo_lead_id']), item['deleted_at']) for item in snapshots]
                if deleted else ([item['raw'] for item in snapshots] if resource=='contacts' else (deal_rows if resource == 'leads' else task_rows)(tenant, snapshots, json.dumps)))
        switch_phase = done and resource == 'leads' and not deleted
        done = done and not switch_phase
        last_input_id = max((int(row[1]) for row in rows), default=0) if resource in ('tasks','leads') else 0
        with self.conn.cursor() as cur:
            if resource in ('tasks','leads') and observation is None:
                from tenant_task_purge_marker import lock_tenant
                lock_tenant(cur,tenant)
            if pipeline_catalog is not None and resource == 'leads' and not deleted:
                from tenant_crm_import_provenance import board_observation_digest, validate_observation
                pipelines, catalog_observation = pipeline_catalog
                validate_observation(cur, tenant, 'pipelines', pipelines, catalog_observation)
                if catalog_observation.raw_digests != tuple((str(p['id']), board_observation_digest('pipelines', p)) for p in pipelines):
                    raise ValueError('Pipeline catalog evidence changed')
            if observation is not None:
                from tenant_crm_import_provenance import validate_observation
                validate_observation(cur, tenant, resource,
                    [item['raw'] for item in snapshots], observation)
            # Also fences an enqueue after reauthorization while this GET ran.
            cur.execute('''SELECT run_id FROM saas_crm_sync_jobs WHERE tenant_id=%s::uuid AND resource=%s
                FOR UPDATE''', (tenant, resource))
            current = cur.fetchone()
            if not current or str(current['run_id']) != str(self.row['run_id']):
                self.conn.rollback()
                return
            matches = connection_id(cur, tenant, lock=True) == self.row['connection_id']
            if not matches:
                self.conn.rollback()
                self.fail(permanent=True)
                return
            if pipeline_catalog is not None and resource == 'leads' and not deleted:
                from tenant_board_columns import store_original
                store_original(cur, catalog_observation.binding, pipelines)
            if rows and resource=='leads':
                from tenant_lead_purge_marker import skip_ids
                from tenant_crm_relation_identity import current_binding
                binding=observation.binding if observation else (
                    current_binding(cur,tenant,lock=False) if deleted else None)
                blocked=skip_ids(cur,tenant,[row[1] for row in rows],binding,lock=False)
                if blocked:
                    rows=[row for row in rows if int(row[1]) not in blocked]
                    snapshots=[item for item in snapshots if int(item['kommo_lead_id']) not in blocked]
            if rows and deleted:
                # Store a tombstone even for a lead not previously cached, so
                # a late historical page cannot reintroduce it as active.
                cur.executemany('''INSERT INTO saas_crm_deals (tenant_id,kommo_lead_id,deleted_at)
                    VALUES (%s::uuid,%s,%s::timestamptz)
                    ON CONFLICT (tenant_id,kommo_lead_id) DO UPDATE SET deleted_at=EXCLUDED.deleted_at
                    WHERE (saas_crm_deals.source_updated_at IS NULL OR
                        saas_crm_deals.source_updated_at<=EXCLUDED.deleted_at)
                    AND (saas_crm_deals.deleted_at IS NULL OR
                        saas_crm_deals.deleted_at<=EXCLUDED.deleted_at)''', rows)
            elif rows and resource == 'contacts':
                from tenant_crm_sync_import import import_contacts
                import_contacts(cur,tenant,rows,observation=observation)
            elif rows and resource == 'leads':
                from tenant_crm_sync_import import import_deals
                raw_rows=[item['raw'] for item in snapshots if item.get('raw')]
                if raw_rows:import_deals(cur,tenant,raw_rows,observation=observation)
                # CRM refresh must not erase chat previews or their timestamps.
                # Do not restore a local archive without proof of a different account.
                observed_account=observation.binding.account_id if observation else None
                cur.executemany('''INSERT INTO saas_crm_deals
                    (tenant_id,kommo_lead_id,pipeline_id,status_id,stage_name,name,contact_name,phone,
                     channel,last_message,last_message_at,source_updated_at,raw)
                    VALUES (%s::uuid,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::timestamptz,%s::timestamptz,%s::jsonb)
                    ON CONFLICT (tenant_id,kommo_lead_id) DO UPDATE SET pipeline_id=EXCLUDED.pipeline_id,
                    status_id=EXCLUDED.status_id,stage_name=EXCLUDED.stage_name,name=EXCLUDED.name,
                    contact_name=CASE WHEN EXCLUDED.contact_name='' THEN saas_crm_deals.contact_name ELSE EXCLUDED.contact_name END,
                    phone=CASE WHEN EXCLUDED.phone='' THEN saas_crm_deals.phone ELSE EXCLUDED.phone END,
                    source_updated_at=EXCLUDED.source_updated_at,raw=EXCLUDED.raw,synced_at=now(),deleted_at=NULL,
                    crm_archived_account=NULL
                    WHERE (saas_crm_deals.source_updated_at IS NULL OR
                        EXCLUDED.source_updated_at>=saas_crm_deals.source_updated_at)
                    AND (saas_crm_deals.crm_archived_account IS NULL OR
                        saas_crm_deals.crm_archived_account<>%s)
                    AND (saas_crm_deals.deleted_at IS NULL OR
                        saas_crm_deals.crm_archived_account<>%s OR
                        EXCLUDED.source_updated_at>saas_crm_deals.deleted_at)
                    AND (saas_crm_deals.synced_at<=COALESCE(%s::timestamptz,clock_timestamp())
                        OR EXCLUDED.source_updated_at>saas_crm_deals.source_updated_at)''',
                    [(*item, observed_account, observed_account, self.row.get('page_started_at')) for item in rows])
            elif rows:
                from tenant_task_purge_marker import skip_ids
                blocked=skip_ids(cur,tenant,[row[1] for row in rows],observation.binding if observation else None)
                if blocked:
                    rows=[row for row in rows if int(row[1]) not in blocked]
                    snapshots=[item for item in snapshots if int(item['kommo_task_id']) not in blocked]
                if rows:
                    cur.executemany('''INSERT INTO saas_crm_tasks
                    (tenant_id,kommo_task_id,kommo_lead_id,text,due_at,responsible_id,completed,raw)
                    VALUES (%s::uuid,%s,%s,%s,%s::timestamptz,%s,%s,%s::jsonb)
                    ON CONFLICT (tenant_id,kommo_task_id) DO UPDATE SET kommo_lead_id=EXCLUDED.kommo_lead_id,
                    text=EXCLUDED.text,due_at=EXCLUDED.due_at,responsible_id=EXCLUDED.responsible_id,
                    completed=EXCLUDED.completed,raw=EXCLUDED.raw,synced_at=now()
                    WHERE COALESCE(CASE WHEN EXCLUDED.raw->>'updated_at' ~ '^[0-9]+$'
                        THEN (EXCLUDED.raw->>'updated_at')::numeric END,0) >=
                        COALESCE(CASE WHEN saas_crm_tasks.raw->>'updated_at' ~ '^[0-9]+$'
                        THEN (saas_crm_tasks.raw->>'updated_at')::numeric END,0)
                    AND (saas_crm_tasks.synced_at<=COALESCE(%s::timestamptz,clock_timestamp()) OR
                        (CASE WHEN EXCLUDED.raw->>'updated_at' ~ '^[0-9]+$' THEN (EXCLUDED.raw->>'updated_at')::numeric END) >
                        (CASE WHEN saas_crm_tasks.raw->>'updated_at' ~ '^[0-9]+$' THEN (saas_crm_tasks.raw->>'updated_at')::numeric END))''',
                    [(*item,self.row.get('page_started_at')) for item in rows])
            if not deleted:
                from tenant_kommo_board_provenance import record as record_board_provenance
                record_board_provenance(cur,tenant,resource,snapshots,observation)
            cur.execute('''UPDATE saas_crm_sync_jobs SET status=%s,next_page=next_page+1,pages_done=pages_done+1,last_record_id=%s,
                records_saved=records_saved+%s,attempts=0,next_attempt_at=now(),updated_at=now(),
                finished_at=CASE WHEN %s THEN now() ELSE NULL END
                ,watermark=CASE WHEN %s AND window_to>0 THEN window_to ELSE watermark END
                ,last_full_sync=CASE WHEN %s AND window_from=0 AND window_to>0 THEN window_to ELSE last_full_sync END
                WHERE tenant_id=%s::uuid AND resource=%s AND run_id=%s::uuid''',
                ('done' if done else 'queued',
                 last_input_id or max((int(item.get('id') or 0) for item in rows) if resource=='contacts' else (int(item[1]) for item in rows),
                     default=int(self.row.get('last_record_id') or 0)),
                 len(rows), done, done, done, tenant, resource, str(self.row['run_id'])))
            if done:
                cur.execute('''INSERT INTO saas_tenant_audit_events
                    (id,tenant_id,action,entity_type,entity_id,payload)
                    VALUES (%s,%s::uuid,'crm_sync','kommo',%s,%s::jsonb)''',
                    (uuid.uuid4(), tenant, resource, json.dumps({'resource':resource,
                        'pages':int(self.row.get('pages_done') or 0)+1,
                        'records':int(self.row.get('records_saved') or 0)+len(rows)})))
            if switch_phase:
                cur.execute('''UPDATE saas_crm_sync_jobs SET phase='deleted',next_page=1,last_record_id=0
                    WHERE tenant_id=%s::uuid AND resource=%s AND run_id=%s::uuid''',
                    (tenant, resource, str(self.row['run_id'])))
        self.conn.commit()

    def fail(self, *, permanent: bool = False) -> None:
        self.conn.rollback()
        with self.conn.cursor() as cur:
            cur.execute('''UPDATE saas_crm_sync_jobs SET attempts=attempts+1,
                status=CASE WHEN %s OR attempts>=2 THEN 'failed' ELSE 'queued' END,
                next_attempt_at=now()+interval '60 seconds',updated_at=now()
                WHERE tenant_id=%s::uuid AND resource=%s AND run_id=%s::uuid''',
                (permanent, str(self.row['tenant_id']), self.row['resource'], str(self.row['run_id'])))
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()
