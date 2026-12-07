"""Durable task command checkpoints with cross-process exclusion.

The session advisory lock survives checkpoint commits, but releases on process
death. Pending external writes are never replayed automatically after a crash.
"""
import json
from tenant_approval_cursor import approval_page_size, decode_approval_cursor, encode_approval_cursor
from tenant_platform import _connect, _ensure_schema, TenantPlatformError


class TaskCommandPending(TenantPlatformError):
    """An external write may have succeeded; do not change the request key."""


class TaskCommandUnavailable(TenantPlatformError):
    """Startup has not installed the existing command table."""


def _require_command_schema(conn):
    """Core startup installs command storage; a request never migrates it."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('saas_task_commands') IS NOT NULL AS ready")
        if not (cur.fetchone() or {}).get('ready'):
            raise TaskCommandUnavailable('Task command storage unavailable.')


class TaskCommandStore:
    def __init__(self, tenant_id: str, actor_id: int, request_id: str, fingerprint: str):
        self.key = (tenant_id, actor_id, request_id)
        self.conn = _connect()
        try:
            _require_command_schema(self.conn)
            with self.conn.cursor() as cur:
                cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked',
                            (':'.join(map(str, self.key)),))
                if not cur.fetchone()['locked']:
                    raise TaskCommandPending('Bu sorğu artıq işlənir. Bir az gözləyin.')
                cur.execute('''INSERT INTO saas_task_commands (tenant_id, actor_id, request_id, fingerprint)
                               VALUES (%s::uuid, %s, %s::uuid, %s) ON CONFLICT DO NOTHING''',
                            (*self.key, fingerprint))
                cur.execute('''SELECT fingerprint, state FROM saas_task_commands
                               WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''', self.key)
                row = cur.fetchone()
                if row['fingerprint'] != fingerprint:
                    raise TenantPlatformError('Eyni sorğu kodu ilə fərqli tapşırıq göndərilib.')
                self.state = row['state'] or {}
            self.conn.commit()
        except BaseException:
            self.conn.close()
            raise

    def save(self, state: dict, *, decision_schema_prepared=False) -> None:
        # Keep the review envelope through provider checkpoints and retries.
        state = {**{key: self.state[key] for key in ('approval', 'task_input', 'completion_input') if key in self.state}, **state}
        from tenant_task_decision_policy import outcome
        decision = outcome(state) if self.state.get('step') not in {'done', 'rejected'} else None
        if decision and not decision_schema_prepared:
            from tenant_task_decision_schema import ensure_schema
            ensure_schema(self.conn)
        with self.conn.cursor() as cur:
            cur.execute('''UPDATE saas_task_commands SET state=%s::jsonb, updated_at=now()
                           WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''',
                        (json.dumps(state), *self.key))
            if state.get('step') == 'waiting_approval' and self.state.get('step') != 'waiting_approval':
                event = 'task_completion_requested' if state.get('completion_input') else 'task_approval_requested'
                # Same transaction as the request; never scan old requests.
                cur.execute('''INSERT INTO saas_approval_notification_events
                               (tenant_id, actor_id, request_id, event)
                               VALUES (%s::uuid, %s, %s::uuid, %s) ON CONFLICT DO NOTHING''',
                            (*self.key, event))
            if decision:
                cur.execute('''INSERT INTO saas_task_decision_events(tenant_id,actor_id,request_id,outcome)
                  VALUES(%s::uuid,%s,%s::uuid,%s) ON CONFLICT DO NOTHING''', (*self.key, decision))
        self.conn.commit()
        self.state = state

    def lock_deal(self, lead_id: int) -> None:
        """Different requests must not reassign the same deal concurrently."""
        with self.conn.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked',
                        (f'task-deal:{self.key[0]}:{lead_id}',))
            if not cur.fetchone()['locked']:
                raise TaskCommandPending('Bu sövdələşmə üzrə başqa əməliyyat işlənir. Bir az gözləyin.')
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def lock_task(self, task_id: int) -> None:
        with self.conn.cursor() as cur:
            cur.execute('SELECT pg_try_advisory_lock(hashtextextended(%s, 0)) AS locked',
                        (f'task-complete:{self.key[0]}:{task_id}',))
            if not cur.fetchone()['locked']:
                raise TaskCommandPending('Bu tapşırıq üzrə başqa əməliyyat işlənir. Bir az gözləyin.')
        self.conn.commit()

    def check_task_completion(self, task_id: int) -> None:
        """Task lock must be held; another request may already await review."""
        with self.conn.cursor() as cur:
            cur.execute('''SELECT request_id FROM saas_task_commands
                           WHERE tenant_id=%s::uuid AND state->'completion_input'->>'task_id'=%s
                             AND state->>'step' NOT IN ('done', 'rejected')
                             AND NOT (actor_id=%s AND request_id=%s::uuid) LIMIT 1''',
                        (self.key[0], str(task_id), self.key[1], self.key[2]))
            if cur.fetchone():
                raise TenantPlatformError('Bu tapşırığın tamamlanması artıq təsdiq gözləyir və ya işlənir.')


def pending_task_approvals(profile: dict) -> list[dict]:
    """Compatibility helper for callers expecting the original list contract."""
    return pending_task_approval_page(profile, limit=200)['approvals']


def pending_task_approval_page(profile: dict, *, limit: object = 50, cursor: str = '') -> dict:
    """Only active administrators with task access can review this tenant."""
    from tenant_policy import TenantPolicy
    policy = TenantPolicy(profile)
    if not policy.privileged or not policy.allows('tasks'):
        raise TenantPlatformError('Təsdiq üçün icazəniz yoxdur.')
    size = approval_page_size(limit)
    after = decode_approval_cursor(cursor, str(profile['tenant_id']))
    predicate = ''
    params = [profile['tenant_id']]
    if after:
        predicate = 'AND (c.created_at, c.actor_id, c.request_id) > (%s::timestamptz, %s::bigint, %s::uuid)'
        params.extend(after)
    params.append(size + 1)
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''SELECT c.actor_id, c.request_id, c.state, c.created_at,
                                  m.display_name AS creator_name, e.display_name AS executor_name
                           FROM saas_task_commands c
                           LEFT JOIN saas_tenant_members m ON m.tenant_id=c.tenant_id AND m.telegram_id=c.actor_id
                           LEFT JOIN saas_tenant_members e ON e.tenant_id=c.tenant_id
                             AND e.telegram_id::text=COALESCE(c.state->'task_input'->>'executor_id', c.state->'completion_input'->>'executor_id')
                           WHERE c.tenant_id=%s::uuid AND c.state ? 'approval'
                             AND c.state->>'step' NOT IN ('done', 'rejected')
                           ''' + predicate + '''
                           ORDER BY c.created_at ASC, c.actor_id ASC, c.request_id ASC LIMIT %s''', tuple(params))
            rows = cur.fetchall()
    has_more = len(rows) > size
    visible = rows[:size]
    approvals = [{'creator_id': row['actor_id'], 'creator_name': row['creator_name'] or 'Əməkdaş',
             'executor_name': row['executor_name'] or 'Əməkdaş',
             'request_id': str(row['request_id']), 'created_at': row['created_at'].isoformat(),
             'step': row['state'].get('step'),
             'kind': 'completion' if row['state'].get('completion_input') else 'creation',
             'task': row['state'].get('completion_input') or row['state'].get('task_input') or {}}
            for row in visible]
    return {'approvals': approvals, 'has_more': has_more,
            'next_cursor': encode_approval_cursor(visible[-1], str(profile['tenant_id'])) if has_more else None}


def approval_command(profile: dict, creator_id: int, request_id: str) -> dict:
    """Read review input by tenant and actor, never by request ID alone."""
    from tenant_policy import TenantPolicy
    policy = TenantPolicy(profile)
    if not policy.privileged or not policy.allows('tasks'):
        raise TenantPlatformError('Təsdiq üçün icazəniz yoxdur.')
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''SELECT state FROM saas_task_commands
                           WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''',
                        (profile['tenant_id'], creator_id, request_id))
            row = cur.fetchone()
    if not row or not (row['state'] or {}).get('approval'):
        raise TenantPlatformError('Təsdiq sorğusu tapılmadı.')
    return row['state']


def task_executor_profiles(profile: dict) -> list[dict]:
    """Minimal active employee snapshots, from one tenant query (no N+1)."""
    from tenant_policy import TenantPolicy
    if not TenantPolicy(profile).allows('tasks'):
        return []
    if not TenantPolicy(profile).privileged:
        return [profile]
    with _connect() as conn:
        _ensure_schema(conn)
        with conn.cursor() as cur:
            cur.execute('''SELECT telegram_id, display_name, role, permissions, active
                           FROM saas_tenant_members WHERE tenant_id=%s::uuid AND active=TRUE
                           ORDER BY display_name, telegram_id''', (profile['tenant_id'],))
            rows = cur.fetchall()
    return [{**profile, **dict(row)} for row in rows]
