import asyncio
import base64
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
from html import unescape
from ipaddress import ip_address
import logging
import os
from pathlib import Path
import re
import ssl
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

from aiohttp import ClientConnectorCertificateError, ClientSession, DummyCookieJar, TCPConnector, web
from aiohttp.test_utils import TestClient, TestServer
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from psycopg.rows import dict_row
import pytest

import tenant_account_store as accounts
import tenant_email_auth
from tenant_auth_api import AuthApiContext, handlers
from tenant_browser_session import COOKIE_NAME, TTL_SECONDS, TenantBrowserSession
from tenant_mobile_a01_login import CALLBACK, ORIGIN, PACKAGE, PREFIX, register
from tenant_platform import member, tenants_for_user
from tenant_platform_core import TenantPlatformError, _ensure_schema

ROOT = Path(__file__).resolve().parents[1]
EMAIL, OTHER_EMAIL = 'owner-a01@example.invalid', 'other-a01@example.invalid'
PASSWORD = 'Local synthetic A01 535!'
OWNER, OTHER = 911001, 911002
PUBLIC_CERT = ('38:A0:07:B4:B1:8E:03:FF:2C:B0:4F:C4:CA:EC:EE:0C:'
               '1C:AF:05:26:7D:1B:D9:52:B9:B2:0C:D1:E5:58:A1:4A')


@contextmanager
def scoped_database(dsn):
    config = conninfo_to_dict(dsn)
    local_target = ('127.0.0.1', '58449', 'native_mobile_fixture')
    if os.environ.get('GITHUB_ACTIONS') == 'true':
        local_target = ('127.0.0.1', '5432', 'postgres')
    if tuple(config.get(key) for key in ('host', 'port', 'dbname')) != local_target or config.get('hostaddr'):
        raise ValueError('An isolated loopback A01 PostgreSQL is required.')
    name = 'a01_login_' + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as root:
        root.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(name)))
    try:
        yield make_conninfo(dsn, dbname=name)
    finally:
        with psycopg.connect(dsn, autocommit=True) as root:
            root.execute(sql.SQL('DROP DATABASE {} WITH (FORCE)').format(sql.Identifier(name)))


def tls_configs(tmp_path):
    now = datetime.now(timezone.utc)
    ca_key, leaf_key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'A01 fixture CA')])

    def certificate(subject, key):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
                .not_valid_after(now+timedelta(minutes=30)))

    ca = (certificate(issuer, ca_key)
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, 'localhost')])
    leaf = (certificate(subject, leaf_key)
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('127.0.0.1'))]), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    cert, key = tmp_path/'fixture-cert.pem', tmp_path/'fixture-key.pem'
    cert.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
    server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server.load_cert_chain(cert, key)
    key.unlink()
    cert.unlink()
    client = ssl.create_default_context(cadata=ca.public_bytes(serialization.Encoding.PEM).decode('ascii'))
    return client, server


@pytest.fixture
def worker(monkeypatch):
    dsn = os.environ.get('BEINTASKBOT_TEST_POSTGRES_DSN')
    if not dsn:
        pytest.skip('Requires isolated loopback PostgreSQL.')
    with scoped_database(dsn) as database:
        monkeypatch.setenv('DATABASE_URL', database)
        monkeypatch.setattr('tenant_platform_schema._schema_ready', False)
        monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'false')
        monkeypatch.setenv('BEINONE_A01_DRAFT_ENABLED', 'false')
        tenant, foreign = str(uuid4()), str(uuid4())
        monkeypatch.setenv('BEINONE_A01_LOGIN_GENERATION', str(uuid4()))

        def connect():
            return psycopg.connect(database, row_factory=dict_row)

        with connect() as conn:
            from tenant_connect_transport import _schema as connect_schema
            from tenant_dialog_lifecycle import migrate as migrate_lifecycle
            _ensure_schema(conn)
            connect_schema(conn)
            with conn.cursor() as cur:
                migrate_lifecycle(cur)
            for company in (tenant, foreign):
                conn.execute("""INSERT INTO saas_tenants(id,slug,name,status,owner_telegram_id)
                    VALUES (%s,%s,'A01 fixture company','active',%s)""", (company, company, OWNER))
                conn.execute("""INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,permissions)
                    VALUES (%s,%s,'owner','[]'),(%s,%s,'operator','["dialogs"]')""",
                             (company, OWNER, company, OTHER))
            for actor, email in ((OWNER, EMAIL), (OTHER, OTHER_EMAIL)):
                conn.execute("""INSERT INTO saas_auth_users(id,actor_id,email,password_hash,tenant_id,verified_at)
                    VALUES (%s,%s,%s,%s,%s,now())""",
                             (uuid4(), actor, email, tenant_email_auth._hash_password(PASSWORD), tenant))

        browser = TenantBrowserSession(secret=lambda: 'local fixture cookie only', member=member,
            identity_allowed=lambda *_: False, membership_error=TenantPlatformError,
            create_session=accounts.create_session, session_active=accounts.session_is_active)
        auth = handlers(AuthApiContext(member=browser.profile, telegram_identity=lambda _: None,
            issue_session=browser.issue, tenants_for_user=tenants_for_user, create_tenant=None,
            list_integrations=None, list_members=None, capabilities=None, disable_browser_push=None,
            role_permissions={}, platform_error=TenantPlatformError, origin=ORIGIN,
            cookie_name=COOKIE_NAME, cookie_ttl=TTL_SECONDS, base_dir=str(ROOT),
            logger=logging.getLogger('test-a01-main'), email_auth=tenant_email_auth))
        app = web.Application()
        app.router.add_get('/login', auth['auth_page'])
        app.router.add_post('/api/platform/auth/email/login', auth['email_login'])
        register(app, origin=ORIGIN, connect=connect, browser_source=browser.source)
        yield app, connect, tenant, foreign


def test_login_over_https_keeps_crm_data_closed(worker, monkeypatch, tmp_path):
    app, connect, tenant, foreign = worker
    verifier, state = 'A'*64, 'B'*48
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    params = {'challenge': challenge, 'state': state}
    approve = PREFIX+'/authorize'
    links = '/.well-known/assetlinks.json'
    dialog = PREFIX+'/dialogs'

    async def exercise():
        tls_client, tls_server = tls_configs(tmp_path)
        server = TestServer(app, host='127.0.0.1')
        await server.start_server(ssl=tls_server)
        async with ClientSession() as untrusted:
            with pytest.raises(ClientConnectorCertificateError):
                await untrusted.get(server.make_url(links))
        async with TestClient(server, connector=TCPConnector(ssl=tls_client), cookie_jar=DummyCookieJar()) as client:
            async def login(email, company):
                response = await client.post('/api/platform/auth/email/login',
                    json={'email': email, 'password': PASSWORD, 'tenant_id': company})
                assert response.status == 200, await response.text()
                assert (await response.json())['redirect'] == '/app'
                return {'Origin': ORIGIN, 'Cookie': COOKIE_NAME + '=' + response.cookies[COOKIE_NAME].value}

            async def consent(headers, expected=200):
                response = await client.post(approve, data=params, headers=headers)
                assert response.status == expected, await response.text()
                if expected != 200:
                    return None
                href = urlsplit(unescape(re.search(r'href="([^"]+)"', await response.text()).group(1)))
                assert href.scheme + '://' + href.netloc == ORIGIN and href.path == CALLBACK
                query = parse_qs(href.query)
                assert query['state'] == [state]
                return query['code'][0]

            async def trade(code, proof=verifier):
                return await client.post(PREFIX+'/exchange', json={'code': code, 'verifier': proof})

            assert (await client.get(links)).status == 404
            assert (await client.get(approve, params=params)).status == 404
            owner_cookie = await login(EMAIL, tenant)
            employee_cookie = await login(OTHER_EMAIL, tenant)
            foreign_cookie = await login(EMAIL, foreign)
            monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'true')

            association = await (await client.get(links)).json()
            assert association == [{'relation': ['delegate_permission/common.handle_all_urls'],
                'target': {'namespace': 'android_app', 'package_name': PACKAGE,
                           'sha256_cert_fingerprints': [PUBLIC_CERT]}}]
            continuation = await client.get(approve, params=params, allow_redirects=False)
            assert continuation.status == 302
            local_login = continuation.headers['Location']
            assert parse_qs(urlsplit(local_login).query)['next'] == [approve+'?'+urlencode(params)]
            page = await client.get(local_login)
            assert page.status == 200
            assert 'mobile-native\\/a01\\/authorize' in await page.text()
            assert (await client.get(approve, params=params, headers=owner_cookie)).status == 200
            assert (await client.get(CALLBACK)).status == 200
            employee_code = await consent(employee_cookie)
            employee_session = await trade(employee_code)
            assert employee_session.status == 200
            employee_bearer = {'Authorization': 'Bearer ' + (await employee_session.json())['token']}
            foreign_code = await consent(foreign_cookie)
            foreign_session = await trade(foreign_code)
            assert foreign_session.status == 200
            foreign_bearer = {'Authorization': 'Bearer ' + (await foreign_session.json())['token']}
            await consent({**owner_cookie, 'Origin': 'https://elsewhere.invalid'}, 403)
            await consent({**owner_cookie, 'Origin': 'null'}, 403)

            code = await consent(owner_cookie)
            assert (await trade(code, 'Z'*64)).status == 401
            results = await asyncio.gather(trade(code), trade(code))
            assert sorted(r.status for r in results) == [200, 401]
            success = next(r for r in results if r.status == 200)
            token = (await success.json())['token']
            bearer = {'Authorization': 'Bearer '+token}
            listed = await client.get(dialog, headers=bearer)
            assert listed.status == 200, await listed.text()
            assert await listed.json() == {'dialogs': [], 'next_offset': None}
            for path, method in [
                (dialog+'/1/history', 'GET'), (dialog+'/1/ai-draft', 'POST'),
                (dialog+'/1/reply', 'POST'), (PREFIX+'/push/device', 'PUT'),
            ]:
                assert (await client.request(method, path, headers=bearer)).status == 404

            code_before_revocation = await consent(owner_cookie)
            with connect() as conn:
                conn.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=%s",
                             (tenant, OWNER))
            assert (await client.get(dialog, headers=bearer)).status == 403
            assert (await trade(code_before_revocation)).status == 403
            await consent(owner_cookie, 403)
            assert (await client.get(dialog, headers=employee_bearer)).status == 200
            assert (await client.get(dialog, headers=foreign_bearer)).status == 200
            with connect() as conn:
                conn.execute("UPDATE saas_tenant_members SET active=true WHERE tenant_id=%s AND telegram_id=%s",
                             (tenant, OWNER))
            assert (await client.delete(PREFIX+'/session', headers=bearer)).status == 204
            assert (await client.get(dialog, headers=bearer)).status == 401
            code = await consent(owner_cookie)
            fresh = await trade(code)
            valid_bearer = {'Authorization': 'Bearer '+(await fresh.json())['token']}
            with connect() as conn:
                conn.execute("UPDATE saas_tenant_browser_sessions SET revoked_at=now() WHERE tenant_id=%s AND actor_id=%s",
                             (tenant, OWNER))
            assert (await client.get(dialog, headers=valid_bearer)).status == 403
            monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'false')
            assert (await client.get(links)).status == 404
            assert (await client.get(dialog, headers=valid_bearer)).status == 404
            await login(OTHER_EMAIL, tenant)

    asyncio.run(exercise())


def test_chromium_can_submit_a01_consent(worker, monkeypatch):
    if os.environ.get('BEINONE_A01_CHROMIUM') != '1':
        pytest.skip('Requires the Chromium integration test environment.')
    from playwright.async_api import async_playwright

    app, _, tenant, _ = worker
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'true')

    async def exercise():
        server = TestServer(app, host='127.0.0.1')
        async with TestClient(server, cookie_jar=DummyCookieJar()) as client:
            origin = str(server.make_url('/')).rstrip('/')
            # Only the isolated fixture accepts this loopback browser origin.
            monkeypatch.setattr('tenant_mobile_a01_login.ORIGIN', origin)
            credentials = {'email': EMAIL, 'password': PASSWORD, 'tenant_id': tenant}
            login = await client.post('/api/platform/auth/email/login', json=credentials)
            assert login.status == 200
            verifier, state = 'V' * 64, 'S' * 48
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            submit = PREFIX + '/authorize'
            async with async_playwright() as playwright:
                executable = os.environ.get('BEINONE_A01_CHROMIUM_EXECUTABLE')
                browser = await playwright.chromium.launch(executable_path=executable)
                try:
                    context = await browser.new_context()
                    await context.add_cookies([{'name': COOKIE_NAME, 'value': login.cookies[COOKIE_NAME].value,
                                                'url': origin}])
                    page = await context.new_page()
                    response = await page.goto(origin + submit + '?' + urlencode({'challenge': challenge, 'state': state}))
                    assert response.status == 200
                    async with page.expect_response(lambda item: item.request.method == 'POST' and
                                                    urlsplit(item.url).path == submit) as posted:
                        await page.get_by_role('button', name='Продолжить в BeinOne').click()
                    response = await posted.value
                    request_headers = await response.request.all_headers()
                    assert request_headers.get('origin') == origin
                    assert request_headers.get('referer') == origin + '/'
                    assert response.status == 200
                    assert response.headers['referrer-policy'] == 'no-referrer'
                    callback = urlsplit(await page.get_by_role('link', name='Открыть BeinOne A01').get_attribute('href'))
                    assert callback.path == CALLBACK
                    query = parse_qs(callback.query)
                    assert query['state'] == [state]
                    exchange = await client.post(PREFIX + '/exchange',
                                                 json={'code': query['code'][0], 'verifier': verifier})
                    assert exchange.status == 200
                finally:
                    await browser.close()

    asyncio.run(exercise())



def test_employee_whatsapp_draft_isolated_from_other_company_and_revoked_membership(worker, monkeypatch, tmp_path):
    import json
    from unittest.mock import Mock

    from tenant_ai_agents_schema import ensure_schema as ensure_agents
    from tenant_chat_ai_schema import ensure_schema as ensure_chat_ai
    from tenant_connect_transport import _schema as connect_schema
    from tenant_dialog_lifecycle import migrate as migrate_lifecycle

    app, connect, tenant, foreign = worker
    channel, unrelated_channel, episode = str(uuid4()), str(uuid4()), str(uuid4())
    address = '15550000002@s.whatsapp.net'
    inbound = uuid4()
    with connect() as conn:
        connect_schema(conn)
        ensure_chat_ai(conn)
        ensure_agents(conn)
        with conn.cursor() as cur:
            migrate_lifecycle(cur)
        conn.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status)
            VALUES (%s,'connect','connected')""",(tenant,))
        for company,source in [(tenant,channel),(foreign,unrelated_channel)]:
            conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
                VALUES (%s,%s,'Synthetic A01 source','connected')""",(company,source))
        for company, source, lead, jid in [(tenant,channel,2,address),
                (tenant,channel,3,'15550000003@s.whatsapp.net'),(foreign,unrelated_channel,4,'15550000004@s.whatsapp.net')]:
            conn.execute("""INSERT INTO saas_connect_conversations
                (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
                VALUES (%s,%s,%s,%s,'Synthetic A01 conversation')""",(company,source,jid,lead))
        conn.execute("""UPDATE saas_tenant_members SET role='manager', permissions='["dialogs","deals"]'
            WHERE tenant_id=%s AND telegram_id=%s""", (tenant,OTHER))
        conn.execute("""INSERT INTO saas_tenant_workflow_policies(tenant_id,policy_key,value,updated_by)
            VALUES (%s,'members',%s::jsonb,%s),(%s,'modules','{"deals":true}',%s)""",
            (tenant,json.dumps({str(OTHER):{'ai_enabled':True}}),OWNER,tenant,OWNER))
        conn.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
            VALUES (%s,'active',now(),true,1)""",(tenant,))
        conn.execute("""INSERT INTO saas_dialog_episodes(tenant_id,id,channel_id,conversation_id,lead_id,accepted_by,operator_id)
            VALUES (%s,%s,%s,%s,2,%s,%s)""",(tenant,episode,channel,address,OTHER,OTHER))
        conn.execute("""INSERT INTO saas_dialog_workflows(tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
            VALUES (%s,%s,%s,%s,'accepted',%s,7)""",(tenant,channel,address,episode,OTHER))
        for ident, company, source, lead, body, raw in [
            (inbound,tenant,channel,2,'Only this synthetic text',{}),
            (uuid4(),tenant,channel,2,'Deleted synthetic text',{'message_deleted':True}),
            (uuid4(),tenant,channel,3,'Other source route stays private',{}),
            (uuid4(),foreign,unrelated_channel,2,'Other tenant stays private',{}),
        ]:
            conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,
                direction,channel,body,happened_at,raw)
                VALUES (%s,%s,%s,%s,'incoming',%s,%s,now(),%s::jsonb)""",
                (ident,company,lead,str(ident),'connect:'+source,body,json.dumps(raw)))
        conn.execute("INSERT INTO saas_ai_agent_settings(tenant_id,enabled) VALUES(%s,true)", (tenant,))
        conn.execute("""INSERT INTO saas_ai_agents(id,tenant_id,name,created_by,enabled,mode,model,scopes)
            VALUES(%s,%s,'Synthetic owner draft agent',%s,true,'manual','gpt-4.1-mini',%s::jsonb)""",
            (uuid4(),tenant,OWNER,json.dumps([{'provider':'connect','channel_id':channel}])))

    for k,v in {
        'BEINONE_A01_LOGIN_ENABLED':'true',
        'BEINONE_A01_DRAFT_ENABLED':'false','AI_TENANT_SPEND_LIMITS_MICROUSD':'{}',
    }.items():
        monkeypatch.setenv(k,v)
    calls=0

    def synthetic_generate(api_key, model, mode, lines, draft, **options):
        nonlocal calls
        calls += 1
        assert lines == [{'speaker':'customer','text':'Only this synthetic text'}]
        if calls == 2:
            with connect() as conn:
                conn.execute("UPDATE saas_crm_messages SET body='Edited synthetic text' WHERE id=%s",(inbound,))
        return 'Local editable draft', {'input_tokens':10,'output_tokens':5,'total_tokens':15}

    forbidden=Mock(side_effect=AssertionError('A draft must not call tools or document approvals.'))
    monkeypatch.setattr('tenant_ai_crm_tool_runtime.automatic_documents',forbidden)
    monkeypatch.setattr('tenant_ai_crm_tool_runtime.prepare',forbidden)
    monkeypatch.setattr('tenant_chat_ai_provider.generate',synthetic_generate)
    monkeypatch.setattr('tenant_ai_agent_key_policy.choose_api_credential',lambda *a,**kw: ('synthetic-only','company'))

    async def exercise():
        tls_client,tls_server=tls_configs(tmp_path)
        server=TestServer(app,host='127.0.0.1')
        await server.start_server(ssl=tls_server)
        async with TestClient(server,connector=TCPConnector(ssl=tls_client),cookie_jar=DummyCookieJar()) as client:
            verifier='X'*64
            challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            login=await client.post('/api/platform/auth/email/login',json={'email':OTHER_EMAIL,'password':PASSWORD,'tenant_id':tenant})
            data={'challenge':challenge,'state':'Y'*48}
            consent=await client.post(PREFIX+'/authorize',data=data,headers={
                'Origin':ORIGIN,'Cookie':COOKIE_NAME+'='+login.cookies[COOKIE_NAME].value})
            assert consent.status==200, await consent.text()
            callback=urlsplit(unescape(re.search(r'href="([^"]+)"',await consent.text()).group(1)))
            exchanged=await client.post(PREFIX+'/exchange',json={'code':parse_qs(callback.query)['code'][0],'verifier':verifier})
            auth={'Authorization':'Bearer '+(await exchanged.json())['token']}
            entry=PREFIX+'/dialogs/2'
            listed=await (await client.get(PREFIX+'/dialogs',headers=auth)).json()
            assert '2' in {dialog['id'] for dialog in listed['dialogs']}
            view=await (await client.get(entry+'/history',headers=auth)).json()
            assert view['draft_only'] and not view['work']['can_ai_draft']
            assert sorted(row['text'] for row in view['messages'])==['','Only this synthetic text']

            def payload():
                return {'request_id':str(uuid4()),'episode':episode,'revision':7}
            assert (await client.post(entry+'/ai-draft',json=payload(),headers=auth)).status==404
            monkeypatch.setenv('BEINONE_A01_DRAFT_ENABLED','true')
            view=await (await client.get(entry+'/history',headers=auth)).json()
            assert view['work']['can_ai_draft'] and view['work']['revision']==7
            assert re.fullmatch('[a-f0-9]{64}',view['draft_scopes']['whatsapp'])
            denied=await client.post(entry+'/ai-draft',json={**payload(),'revision':6},headers=auth)
            assert denied.status==409 and calls==0,await denied.text()
            draft=await client.post(entry+'/ai-draft',json=payload(),headers=auth)
            assert draft.status==200,await draft.text()
            assert await draft.json()=={'status':'ready','text':'Local editable draft'}
            stale=await client.post(entry+'/ai-draft',json=payload(),headers=auth)
            assert stale.status==409 and 'text' not in await stale.json()
            assert (await client.post(entry+'/text',json={},headers=auth)).status==404
            assert (await client.get(PREFIX+'/dialogs/4/history',headers=auth)).status==404

            with connect() as conn:
                conn.execute("UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=%s",
                             (tenant,OTHER))
            assert (await client.get(entry+'/history',headers=auth)).status==403
            assert (await client.post(entry+'/ai-draft',json=payload(),headers=auth)).status==403
            assert calls==2

    asyncio.run(exercise())
    forbidden.assert_not_called()
    with connect() as conn:
        assert conn.execute("SELECT count(*) FROM saas_crm_messages WHERE direction='outgoing'").fetchone()['count']==0
