"""Disposable loopback PostgreSQL and HTTPS; no FCM or external traffic."""
import asyncio
import os
import secrets
from uuid import uuid4

from aiohttp import ClientSession, DummyCookieJar, TCPConnector, web
from aiohttp.test_utils import TestServer
from cryptography.fernet import Fernet
import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
import pytest

from test_tenant_mobile_a01_login import tls_configs
from tenant_mobile_a01_login import Denied, PREFIX, configured
import tenant_mobile_a01_push_binding as push


def test_device_registration_background_grant_and_revocation(monkeypatch, tmp_path):
    dsn = os.environ.get('BEINONE_A01_PUSH_FIXTURE_DSN')
    if not dsn:
        pytest.skip('Requires isolated loopback PostgreSQL.')
    p = conninfo_to_dict(dsn)
    if (p.get('host'), p.get('dbname')) != ('127.0.0.1', 'native_push_fixture') or p.get('hostaddr'):
        raise ValueError('Requires isolated loopback PostgreSQL.')
    schema = 'a01_push_' + uuid4().hex
    with psycopg.connect(dsn) as root:
        root.execute('CREATE SCHEMA ' + schema)
    def connect():
        return psycopg.connect(dsn, options='-csearch_path=' + schema, row_factory=dict_row)

    tenant, other = str(uuid4()), str(uuid4())
    browser, foreign_browser = str(uuid4()), str(uuid4())
    native, foreign_native = (secrets.token_urlsafe(32) for _ in range(2))
    installed, unknown = (str(uuid4()) for _ in range(2))
    device_token = secrets.token_urlsafe(48)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_LOGIN_GENERATION',str(uuid4()))
    monkeypatch.setenv(push.KEY_ENV,Fernet.generate_key().decode('ascii'))
    monkeypatch.delenv(push.ENABLED_ENV, raising=False)
    scope = configured()
    try:
        with connect() as conn:
            conn.execute("""CREATE TABLE saas_tenants(id UUID PRIMARY KEY,status TEXT);
            CREATE TABLE saas_tenant_members(tenant_id UUID,telegram_id BIGINT,active BOOLEAN);
            CREATE TABLE saas_tenant_browser_sessions(id UUID PRIMARY KEY,tenant_id UUID,actor_id BIGINT,
                revoked_at TIMESTAMPTZ,expires_at TIMESTAMPTZ);
            CREATE TABLE saas_auth_users(actor_id BIGINT,status TEXT,verified_at TIMESTAMPTZ,
                disabled_at TIMESTAMPTZ,force_password_change BOOLEAN);
            CREATE TABLE saas_a01_mobile_auth(digest TEXT PRIMARY KEY,browser_id UUID,challenge TEXT,expires_at TIMESTAMPTZ)""")
            push.migrate(conn.cursor())
            for company, actor, sid, ticket in ((tenant,11,browser,native),(other,22,foreign_browser,foreign_native)):
                conn.execute("INSERT INTO saas_tenants VALUES(%s,'active')",(company,))
                conn.execute("INSERT INTO saas_tenant_members VALUES(%s,%s,true)",(company,actor))
                conn.execute("INSERT INTO saas_tenant_browser_sessions VALUES(%s,%s,%s,NULL,now()+interval '1 day')",(sid,company,actor))
                conn.execute("INSERT INTO saas_a01_mobile_auth VALUES(%s,%s,NULL,now()+interval '30 minutes')",
                             (scope.digest('session',ticket),sid))

        def gate(handler):
            async def call(request):
                try:
                    return await handler(request, configured())
                except Denied as exc:
                    return web.Response(status=exc.status)
            return call
        app = web.Application()
        push.register_device(app, gate=gate, connect=connect)
        url_path = PREFIX + '/push/device'
        async def exercise():
            tls_client, tls_server = tls_configs(tmp_path)
            server = TestServer(app,host='127.0.0.1')
            await server.start_server(ssl=tls_server)
            async with server:
                assert server.make_url(url_path).scheme == 'https'
                async with ClientSession(connector=TCPConnector(ssl=tls_client),cookie_jar=DummyCookieJar()) as http:
                    data = {'installation':installed,'token':device_token,'preview':True}
                    async def req(token, body, code, path=url_path):
                        headers={'Authorization':'Bearer '+token} if token else {'Cookie':'crm=synthetic-cookie'}
                        async with http.put(server.make_url(path),json=body,headers=headers) as res:
                            assert res.status == code, await res.text()
                            if code == 200:
                                assert res.headers['Cache-Control']=='no-store'
                                return (await res.json())['preview_token']
                    await req(native,data,404)
                    monkeypatch.setenv(push.ENABLED_ENV,'true')
                    await req(None,data,401)
                    await req(native,{**data,'tenant_id':other},400)
                    await req(native,{**data,'preview':False},400)
                    await req(native,data,400,url_path+'?tenant_id='+other)
                    preview = await req(native,data,200)
                    assert preview != native
                    assert await req(native,data,200) == preview
                    await req(foreign_native,data,409)
                    await req(foreign_native,{**data,'installation':unknown},409)
                    # Rotate an old FCM token; prior preview fails even if intentionally delayed.
                    new_preview = await req(native,{**data,'token':secrets.token_urlsafe(48)},200)
                    assert new_preview != preview
                    with connect() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE saas_a01_mobile_auth SET expires_at=now()-interval '1 hour' WHERE digest=%s",
                                    (scope.digest('session',native),))
                        device = push.lock_preview_device(cur,scope,installed,new_preview)
                        assert str(device['tenant_id'])==tenant
                        assert device_token.encode('ascii') not in bytes(device['encrypted_token'])
                    await req(native,data,401)
                    await req(new_preview,data,401) # preview isn't a login bearer
                    for candidate, install in ((preview,installed), (new_preview,unknown)):
                        with connect() as conn, conn.cursor() as cur, pytest.raises(Denied):
                            push.lock_preview_device(cur,scope,install,candidate)
                    new_native = secrets.token_urlsafe(32)
                    with connect() as conn, conn.cursor() as cur:
                        cur.execute("INSERT INTO saas_a01_mobile_auth VALUES(%s,%s,NULL,now()+interval '30 minutes')",
                                    (scope.digest('session',new_native),browser))
                    latest_preview = await req(new_native,{**data,'token':secrets.token_urlsafe(48)},200)
                    assert latest_preview != new_preview
                    with connect() as conn, conn.cursor() as cur:
                        push.retire_session(cur,scope,native)
                        assert str(push.lock_preview_device(cur,scope,installed,latest_preview)['tenant_id']) == tenant
                    with connect() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11",(tenant,))
                    with connect() as conn, conn.cursor() as cur, pytest.raises(Denied):
                        push.lock_preview_device(cur,scope,installed,latest_preview)
                    with connect() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE saas_tenant_members SET active=true WHERE tenant_id=%s AND telegram_id=11",(tenant,))
                        cur.execute("UPDATE saas_tenant_browser_sessions SET revoked_at=now() WHERE id=%s",(browser,))
                    with connect() as conn, conn.cursor() as cur, pytest.raises(Denied):
                        push.lock_preview_device(cur,scope,installed,latest_preview)
                    with connect() as conn, conn.cursor() as cur:
                        cur.execute("UPDATE saas_tenant_browser_sessions SET revoked_at=NULL WHERE id=%s",(browser,))
                        push.retire_session(cur,scope,new_native)
                    with connect() as conn, conn.cursor() as cur, pytest.raises(Denied):
                        push.lock_preview_device(cur,scope,installed,latest_preview)
        asyncio.run(exercise())
    finally:
        with psycopg.connect(dsn) as root:
            root.execute('DROP SCHEMA ' + schema + ' CASCADE')
