"""Per-employee read cursors for exact native TikTok routes; no message copies."""
import json
import os

from aiohttp import web
from psycopg import Error as PostgresError

from tenant_ai_agents_api import _expected
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import session_io, with_capacity_response

TABLE='saas_zernio_tiktok_dialog_reads'
ENDPOINT='/api/platform/integrations/tiktok/zernio/dialogs/read'


def provision(cur):
    cur.execute(f'''CREATE TABLE IF NOT EXISTS {TABLE}(
      tenant_id uuid NOT NULL,source_id uuid NOT NULL,account_id text NOT NULL,
      incarnation uuid NOT NULL,conversation_id text NOT NULL,actor bigint NOT NULL,
      observed_at timestamptz NOT NULL,message_id text NOT NULL,
      PRIMARY KEY(tenant_id,source_id,account_id,incarnation,conversation_id,actor),
      FOREIGN KEY(tenant_id,source_id,account_id) REFERENCES
        saas_zernio_tiktok_bindings(tenant_id,source_id,account_id) ON DELETE CASCADE)''')


def ready(cur):
    cur.execute('SELECT to_regclass(%s) IS NOT NULL AS ready',(TABLE,))
    return cur.fetchone()['ready']


def list_predicate(cur, alias, actor, incarnation):
    """Use the same authorized incoming evidence as the displayed unread badge."""
    from tenant_zernio_dialog_read import _STAFF_MESSAGE_PROOF
    if alias not in {'c', 'w'}:
        raise ValueError('Unexpected queue alias')
    has_cursor=ready(cur)
    cursor_join=f"""LEFT JOIN {TABLE} r
      ON (r.tenant_id,r.source_id,r.account_id,r.incarnation,r.conversation_id,r.actor)=
         (m.tenant_id,m.source_id,m.account_id,b.incarnation,m.conversation_id,%s)""" if has_cursor else ''
    cursor_condition='AND (r.actor IS NULL OR (m.first_observed_at,m.platform_message_id)>(r.observed_at,r.message_id))' if has_cursor else ''
    return (f"""EXISTS(SELECT 1 FROM saas_zernio_tiktok_messages m
      JOIN saas_zernio_tiktok_bindings b USING(tenant_id,source_id,account_id)
      {cursor_join}
      WHERE (m.tenant_id,m.source_id,m.account_id,m.conversation_id)=
        ({alias}.tenant_id,{alias}.source_id,{alias}.account_id,{alias}.conversation_id)
        AND b.incarnation=%s::uuid AND b.state='active' AND m.direction='incoming'
        AND {_STAFF_MESSAGE_PROOF} {cursor_condition})""",
        (*((actor,) if has_cursor else ()),incarnation))


def _unread(cur,scope,actor,threads):
    if not threads:return {}
    from tenant_zernio_dialog_read import _STAFF_MESSAGE_PROOF
    tenant,source,account,incarnation=scope
    has_cursor=ready(cur)
    cursor_join=f'''LEFT JOIN {TABLE} r ON (r.tenant_id,r.source_id,r.account_id,r.incarnation,r.conversation_id,r.actor)=
        (m.tenant_id,m.source_id,m.account_id,b.incarnation,m.conversation_id,%s)''' if has_cursor else ''
    cursor_condition='AND (r.actor IS NULL OR (m.first_observed_at,m.platform_message_id)>(r.observed_at,r.message_id))' if has_cursor else ''
    cur.execute(f'''SELECT DISTINCT ON (m.conversation_id) m.conversation_id,
      count(*) OVER (PARTITION BY m.conversation_id)::int AS unread_count,
      m.platform_message_id AS unread_message_id,m.first_observed_at AS unread_message_at
      FROM saas_zernio_tiktok_messages m JOIN saas_zernio_tiktok_bindings b
        USING(tenant_id,source_id,account_id)
      {cursor_join}
      WHERE (m.tenant_id,m.source_id,m.account_id,b.incarnation)=(%s::uuid,%s::uuid,%s,%s::uuid)
        AND b.state='active' AND m.conversation_id=ANY(%s::text[]) AND m.direction='incoming'
        AND {_STAFF_MESSAGE_PROOF}
        {cursor_condition}
      ORDER BY m.conversation_id,m.first_observed_at DESC,m.platform_message_id DESC''',
      (*((actor,) if has_cursor else ()),tenant,source,account,incarnation,threads))
    return {row['conversation_id']:row for row in cur.fetchall()}


def counts(cur,scope,actor,threads):
    return {thread:row['unread_count'] for thread,row in _unread(cur,scope,actor,threads).items()}


def enrich(cur,scope,actor,page):
    rows=page.get('dialogs',[])
    unread=_unread(cur,scope,actor,[row['thread'] for row in rows])
    for row in rows:
        item=unread.get(row['thread'])
        row['unread_count']=item['unread_count'] if item else 0
        if item:
            row.update(unread_message_id=item['unread_message_id'],
                       unread_message_at=item['unread_message_at'].isoformat())
    return page


def mark(cur,profile,receiver,thread,revision,message_id,*,staff_enabled):
    from tenant_zernio_dialog_read import history,staff_history,_STAFF_MESSAGE_PROOF
    from tenant_zernio_staff_access import principal
    from tenant_zernio_outbox import _id
    thread,message_id=_id(thread),_id(message_id)
    subject=principal(cur,profile,receiver.source_id,receiver.account_id,receiver.incarnation,receiver=receiver)
    # Reuse the same independent route/work authorization as ordinary history.
    if subject.owner:
        history(cur,profile,receiver.source_id,receiver.account_id,receiver.incarnation,thread,
                expected_revision=revision,fresh_scope=receiver,limit=1)
    elif staff_enabled:
        staff_history(cur,profile,receiver,thread,expected_revision=revision,limit=1)
    else:raise TenantLinearError('dialog_unavailable',404)
    if not ready(cur):raise TenantLinearError('unavailable',503)
    cur.execute(f'''INSERT INTO {TABLE}(tenant_id,source_id,account_id,incarnation,conversation_id,actor,observed_at,message_id)
      SELECT m.tenant_id,m.source_id,m.account_id,b.incarnation,m.conversation_id,%s,m.first_observed_at,m.platform_message_id
      FROM saas_zernio_tiktok_messages m JOIN saas_zernio_tiktok_bindings b USING(tenant_id,source_id,account_id)
      WHERE (m.tenant_id,m.source_id,m.account_id,b.incarnation)=(%s::uuid,%s::uuid,%s,%s::uuid)
        AND m.conversation_id=%s AND m.platform_message_id=%s AND m.direction='incoming'
        AND b.state='active' AND {_STAFF_MESSAGE_PROOF}
      ON CONFLICT(tenant_id,source_id,account_id,incarnation,conversation_id,actor) DO UPDATE
        SET observed_at=excluded.observed_at,message_id=excluded.message_id
        WHERE (excluded.observed_at,excluded.message_id)>({TABLE}.observed_at,{TABLE}.message_id) RETURNING message_id''',
      (subject.actor,*receiver.scope[:2],receiver.account_id,receiver.incarnation,thread,message_id))
    # Reject guessed/foreign message IDs even when an older cursor already exists.
    if not cur.fetchone():
        cur.execute(f'''SELECT 1 FROM saas_zernio_tiktok_messages m JOIN saas_zernio_tiktok_bindings b
          USING(tenant_id,source_id,account_id) WHERE
          (m.tenant_id,m.source_id,m.account_id,b.incarnation)=(%s::uuid,%s::uuid,%s,%s::uuid)
          AND m.conversation_id=%s AND m.platform_message_id=%s AND m.direction='incoming'
          AND b.state='active' AND {_STAFF_MESSAGE_PROOF}''',
          (*receiver.scope[:2],receiver.account_id,receiver.incarnation,thread,message_id))
        if not cur.fetchone():raise TenantLinearError('dialog_unavailable',404)
    scope=(*receiver.scope[:2],receiver.account_id,receiver.incarnation)
    return {'message_id':message_id,'unread_count':counts(cur,scope,subject.actor,[thread]).get(thread,0)}


def route(*,member,canonical_origin,connection=None,env=None):
    from tenant_zernio_webhook import configured_receiver
    from tenant_zernio_dialog_api import HEADERS
    from tenant_zernio_direct_work_api import _object
    env=os.environ if env is None else env
    receiver=configured_receiver(env)
    if not canonical_origin or receiver is None or env.get('ZERNIO_TIKTOK_FRESH_READ_ENABLED')!='1':return None
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect
    def execute(profile,data):
        with connection() as conn,conn.cursor() as cur:
            cur.execute("SET LOCAL statement_timeout='5s'")
            return mark(cur,profile,receiver,data['thread'],data['expected_source_revision'],data['message_id'],
                        staff_enabled=env.get('ZERNIO_TIKTOK_STAFF_READ_ENABLED')=='1')
    @with_capacity_response
    async def handler(request):
        def reply(status,**data):return web.json_response(data,status=status,headers=HEADERS)
        if request.headers.get('Origin','').rstrip('/')!=canonical_origin.rstrip('/') or request.headers.get('Sec-Fetch-Site')=='cross-site':
            return reply(403,error='unavailable')
        if request.content_type!='application/json' or request.query_string:return reply(400,error='invalid_request')
        try:
            profile=await session_io.run(member,request,owner_only=False)
            if not isinstance(profile,dict) or str(profile.get('tenant_id'))!=receiver.tenant_id:return reply(404,error='unavailable')
            raw=bytearray()
            async for chunk in request.content.iter_chunked(1024):
                raw.extend(chunk)
                if len(raw)>4096:return reply(400,error='invalid_request')
            data=json.loads(raw,object_pairs_hook=_object)
            if type(data) is not dict or set(data)!={'expected_tenant_id','expected_user_id','channel_id','thread','expected_source_revision','message_id'}:
                return reply(400,error='invalid_request')
            _expected(data,profile)
            if data['channel_id']!=receiver.source_id:return reply(404,error='unavailable')
            return reply(200,**await session_io.run(execute,profile,data))
        except TenantLinearError as error:return reply(error.status,error='unavailable')
        except (ValueError,TypeError,KeyError,RecursionError):return reply(400,error='invalid_request')
        except PostgresError:return reply(503,error='unavailable')
    return 'POST',ENDPOINT,handler
