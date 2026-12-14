"""CRM snapshot persistence; dependencies injected, no platform imports.

Public platform wrappers retain their contracts. This repository does not
own schema migrations, authorization, provider requests or legacy data.
"""
from contextlib import AbstractContextManager
import json
from typing import Callable, Protocol
import uuid
from tenant_crm_queries import deal_filters, task_filters, public_crm_row
from tenant_crm_snapshots import deal_rows, task_rows
from tenant_message_snapshots import message_rows


class Cursor(Protocol):
    def execute(self, sql: str, parameters: object) -> object: ...
    def executemany(self, sql: str, rows: list) -> object: ...
    def fetchone(self) -> dict | None: ...
    def fetchall(self) -> list[dict]: ...


class Connection(Protocol):
    def cursor(self) -> AbstractContextManager[Cursor]: ...
    def commit(self) -> None: ...


class CRMRepository:
    def __init__(self, connect: Callable[[], AbstractContextManager[Connection]],
                 ensure_schema: Callable[[Connection], None], *,
                 serialize: Callable[[object], str] = json.dumps,
                 payload: Callable[[dict], dict] = public_crm_row,
                 id_factory: Callable[[], uuid.UUID] = uuid.uuid4):
        self.connect = connect
        self.ensure_schema = ensure_schema
        self.serialize = serialize
        self.payload = payload
        self.id_factory = id_factory

    def _write(self, sql: str, rows: list, *, kommo_lead_tenant=None, kommo_message_fence=None) -> int:
        if not rows:
            return 0
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                # psycopg pipelines executemany: one batch, one transaction.
                if kommo_lead_tenant is not None:
                    from tenant_lead_purge_marker import skip_ids
                    blocked=skip_ids(cur,kommo_lead_tenant,[row[1] for row in rows])
                    rows=[row for row in rows if int(row[1]) not in blocked]
                if kommo_message_fence is not None:
                    from tenant_kommo_message_purge_marker import filter_batch
                    rows=filter_batch(cur,*kommo_message_fence,rows)
                if rows: cur.executemany(sql, rows)
            conn.commit()
        return len(rows)

    def upsert_deals(self, *, tenant_id: str, deals: list[dict]) -> int:
        rows = deal_rows(tenant_id, deals, self.serialize)
        return self._write("""
                    INSERT INTO saas_crm_deals
                    (tenant_id, kommo_lead_id, pipeline_id, status_id, stage_name, name, contact_name, phone,
                     channel, last_message, last_message_at, source_updated_at, raw, synced_at)
                    VALUES (%s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s::timestamptz, %s::timestamptz, %s::jsonb, now())
                    ON CONFLICT (tenant_id, kommo_lead_id) DO UPDATE SET
                        pipeline_id = EXCLUDED.pipeline_id, status_id = EXCLUDED.status_id,
                        stage_name = EXCLUDED.stage_name, name = EXCLUDED.name,
                        contact_name = EXCLUDED.contact_name, phone = EXCLUDED.phone,
                        channel = EXCLUDED.channel, last_message = EXCLUDED.last_message,
                        last_message_at = EXCLUDED.last_message_at,
                        source_updated_at = EXCLUDED.source_updated_at, raw = EXCLUDED.raw, synced_at = clock_timestamp()
                """, rows, kommo_lead_tenant=tenant_id)

    def list_deals(self, *, tenant_id: str, search: str = '', pipeline_ids: list[int] | None = None,
                   status_ids: list[int] | None = None, limit: int = 100, offset: int = 0,
                   scope: list[dict] | None = None, creator_id: int | None = None,
                   native_placement_pipeline: str | None = None, search_actor_id=None, lead_id=None, priority_actor_id=None) -> tuple[list[dict], int]:
        safe_limit = max(1, min(int(limit or 100), 200))
        safe_offset = max(0, int(offset or 0))
        with self.connect() as conn:
            self.ensure_schema(conn)
            if search_actor_id is not None and str(search or '').strip():
                conn.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
            with conn.cursor() as cur:
                linked_ids = []
                if search_actor_id is not None and str(search or '').strip():
                    from tenant_task_flow import _profiles, TaskFlowError
                    from tenant_retained_client_search import deals
                    from tenant_policy import TenantPolicy
                    try:
                        live, _ = _profiles(cur, tenant_id, int(search_actor_id))
                    except TaskFlowError as exc:
                        if exc.status != 403:
                            raise
                        return [], 0
                    policy = TenantPolicy(live)
                    if not policy.kommo_access():
                        return [], 0
                    scope, creator_id = policy.kommo_pipeline_scope(), policy.kommo_user_id()
                    linked_ids = deals(cur, live, search, lead_id=lead_id)
                where, values = deal_filters(tenant_id=tenant_id, search=search, pipeline_ids=pipeline_ids,
                    status_ids=status_ids, scope=scope, creator_id=creator_id, linked_ids=linked_ids)
                if lead_id is not None:
                    where += ' AND kommo_lead_id=%s'
                    values.append(lead_id)
                from tenant_kommo_local_state import enabled, join
                from tenant_crm_relation_identity import current_binding
                company_badges, priority_args, company_order = {}, [], ''
                if priority_actor_id is not None:
                    from tenant_scoped_access_store import read_access_profile
                    from tenant_kommo_company_priority import deal_badges
                    from tenant_new_company_priority import settings
                    fresh = read_access_profile(cur, tenant_id, priority_actor_id)
                    company_badges = deal_badges(cur, fresh, lead_ids=[lead_id] if lead_id is not None else None)
                    if company_badges and 'deals' in settings(fresh)['queues']:
                        company_order = '(kommo_lead_id=ANY(%s::bigint[])) DESC, '
                        priority_args = [list(map(int, company_badges))]
                if native_placement_pipeline is not None:
                    from tenant_crm_relation_identity import kommo_connected
                    from tenant_kommo_native_placement import project_rows, ready
                    if not enabled(tenant_id) or kommo_connected(cur,tenant_id) or not ready(cur):
                        return [], 0
                    # Restrict candidates in SQL, then verify current source proof before pagination.
                    cur.execute(f'''SELECT d.* FROM saas_crm_deals d WHERE {where}
                        AND EXISTS (SELECT 1 FROM saas_crm_board_provenance b
                           JOIN saas_crm_kommo_local_state l USING(tenant_id,resource,external_id,account_id,connection_generation)
                           WHERE b.tenant_id=d.tenant_id AND b.external_id=d.kommo_lead_id AND b.resource='leads'
                           AND l.value->'native_placement'->>'pipeline_id'=%s)
                        ORDER BY last_message_at DESC NULLS LAST, source_updated_at DESC NULLS LAST,
                                 synced_at DESC, kommo_lead_id DESC''', [*values,native_placement_pipeline])
                    placed = [row for row in project_rows(cur,tenant_id,cur.fetchall())
                              if (row.get('native_placement') or {}).get('pipeline_id')==native_placement_pipeline]
                    if company_order:
                        placed.sort(key=lambda row: str(row['kommo_lead_id']) not in company_badges)
                    page = placed[safe_offset:safe_offset+safe_limit]
                    for row in page:
                        if badges := company_badges.get(str(row['kommo_lead_id'])):
                            row['new_companies'] = badges
                    return [self.payload(row) for row in page], len(placed)
                binding = current_binding(cur,tenant_id,lock=False) if enabled(tenant_id) else None
                table = 'saas_crm_deals'
                prefix = ''
                if binding:
                    source_where, source_args = deal_filters(tenant_id=tenant_id,scope=scope,creator_id=creator_id)
                    if lead_id is not None:
                        source_where += ' AND kommo_lead_id=%s'
                        source_args.append(lead_id)
                    overlay_join, overlay_args = join('leads',binding,'d')
                    prefix = f'''WITH effective AS (
                        SELECT e.*,local_kommo.value AS local_value
                        FROM (SELECT * FROM saas_crm_deals WHERE {source_where}) d
                        {overlay_join}
                        CROSS JOIN LATERAL jsonb_populate_record(NULL::saas_crm_deals,
                            to_jsonb(d) || COALESCE(local_kommo.value,'{{}}'::jsonb)) e
                    ) '''
                    values = [*source_args,*overlay_args,*values]
                    table = 'effective'
                if lead_id is None:
                    cur.execute(f'{prefix}SELECT count(*) AS total FROM {table} WHERE {where}', values)
                    total = int((cur.fetchone() or {}).get('total') or 0)
                cur.execute(f'{prefix}SELECT * FROM {table} WHERE {where} '
                            f'ORDER BY {company_order}last_message_at DESC NULLS LAST, source_updated_at DESC NULLS LAST, synced_at DESC, kommo_lead_id DESC '
                            'LIMIT %s OFFSET %s', [*values, *priority_args, safe_limit, safe_offset])
                rows = cur.fetchall()
                if lead_id is not None:
                    total = len(rows)
                from tenant_kommo_board_provenance import revisions
                proof = revisions(cur,tenant_id,'leads',[row['kommo_lead_id'] for row in rows],
                    expected_raw={str(row['kommo_lead_id']):row.get('raw') or {} for row in rows},
                    **({'binding':binding} if binding else {}))
                if binding:
                    from tenant_kommo_local_deal import project
                    rows = [project(row,row.pop('local_value'),proof.get(str(row['kommo_lead_id']))) for row in rows]
                else:
                    rows = [{**row,'source_revision':proof.get(str(row['kommo_lead_id']))} for row in rows]
                from tenant_kommo_native_placement import project_rows
                rows=project_rows(cur,tenant_id,rows)
                for row in rows:
                    if badges := company_badges.get(str(row['kommo_lead_id'])):
                        row['new_companies'] = badges
        return [self.payload(row) for row in rows], total

    def _one(self, sql: str, parameters: tuple) -> dict | None:
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(sql, parameters)
                row = cur.fetchone()
        return self.payload(row) if row else None

    def get_deal(self, *, tenant_id: str, kommo_lead_id: int) -> dict | None:
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute('SELECT * FROM saas_crm_deals WHERE tenant_id = %s::uuid AND kommo_lead_id = %s AND deleted_at IS NULL',
                            (tenant_id, int(kommo_lead_id)))
                row = cur.fetchone()
                if row:
                    from tenant_kommo_board_provenance import revisions
                    proof = revisions(cur, tenant_id, 'leads', [row['kommo_lead_id']],
                                      expected_raw={str(row['kommo_lead_id']): row.get('raw') or {}})
                    row = {**row, 'source_revision': proof.get(str(row['kommo_lead_id']))}
                    from tenant_kommo_native_placement import project_rows
                    row=project_rows(cur,tenant_id,[row])[0]
        return self.payload(row) if row else None

    def get_task(self, *, tenant_id: str, kommo_task_id: int) -> dict | None:
        where, values = task_filters(tenant_id=tenant_id)
        return self._one(f'SELECT * FROM saas_crm_tasks WHERE {where} AND kommo_task_id=%s',
                         (*values, int(kommo_task_id)))

    def upsert_tasks(self, *, tenant_id: str, tasks: list[dict]) -> int:
        rows = task_rows(tenant_id, tasks, self.serialize)
        sql = """
                    INSERT INTO saas_crm_tasks
                    (tenant_id, kommo_task_id, kommo_lead_id, text, due_at, responsible_id, completed, raw, synced_at)
                    VALUES (%s::uuid, %s, %s, %s, %s::timestamptz, %s, %s, %s::jsonb, now())
                    ON CONFLICT (tenant_id, kommo_task_id) DO UPDATE SET
                        kommo_lead_id = EXCLUDED.kommo_lead_id, text = EXCLUDED.text, due_at = EXCLUDED.due_at,
                        responsible_id = EXCLUDED.responsible_id, completed = EXCLUDED.completed,
                        raw = EXCLUDED.raw, synced_at = clock_timestamp()
                """
        if not rows:
            return 0
        from tenant_task_purge_marker import lock_tenant, ready, skip_ids
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                if ready(cur):
                    lock_tenant(cur,tenant_id)
                    blocked=skip_ids(cur,tenant_id,[row[1] for row in rows])
                    rows=[row for row in rows if int(row[1]) not in blocked]
                if rows:
                    cur.executemany(sql,rows)
            conn.commit()
        return len(rows)

    def list_tasks(self, *, tenant_id: str, responsible_id: int | None = None,
                   scope: dict | None = None, limit: int = 100) -> list[dict]:
        if responsible_id == 0:
            return []
        where, values = task_filters(tenant_id=tenant_id, responsible_id=responsible_id, scope=scope)
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute(f'SELECT * FROM saas_crm_tasks WHERE {where} '
                            'ORDER BY completed ASC, due_at ASC NULLS LAST, synced_at DESC LIMIT %s',
                            [*values, max(1, min(int(limit or 100), 200))])
                rows = cur.fetchall()
        return [self.payload(row) for row in rows]

    def upsert_messages(self, *, tenant_id: str, kommo_lead_id: int, messages: list[dict], expected_connection=None) -> int:
        rows = message_rows(tenant_id, kommo_lead_id, messages, self.serialize, self.id_factory)
        return self._write("""
                    INSERT INTO saas_crm_messages
                    (id, tenant_id, kommo_lead_id, external_id, direction, channel, author_name,
                     body, message_type, media_url, happened_at, raw)
                    VALUES (%s, %s::uuid, %s, %s, %s, %s, %s, %s, %s, %s, %s::timestamptz, %s::jsonb)
                    ON CONFLICT (tenant_id, external_id) DO UPDATE SET
                        direction = EXCLUDED.direction, channel = EXCLUDED.channel,
                        author_name = EXCLUDED.author_name, body = EXCLUDED.body,
                        message_type = EXCLUDED.message_type, media_url = EXCLUDED.media_url,
                        happened_at = EXCLUDED.happened_at, raw = EXCLUDED.raw
                """, rows,kommo_message_fence=(tenant_id,expected_connection) if expected_connection is not None else None)

    def list_messages(self, *, tenant_id: str, kommo_lead_id: int, limit: int = 120) -> list[dict]:
        with self.connect() as conn:
            self.ensure_schema(conn)
            with conn.cursor() as cur:
                cur.execute("""
                SELECT * FROM (
                    SELECT external_id, direction, channel, author_name, body, message_type, media_url, happened_at, created_at
                    FROM saas_crm_messages
                    WHERE tenant_id = %s::uuid AND kommo_lead_id = %s
                    ORDER BY COALESCE(happened_at,created_at) DESC, external_id DESC
                    LIMIT %s
                ) recent
                ORDER BY COALESCE(happened_at,created_at) ASC, external_id ASC
            """, (tenant_id, int(kommo_lead_id), max(1, min(int(limit or 120), 300))))
                rows = cur.fetchall()
        return [self.payload(row) for row in rows]
