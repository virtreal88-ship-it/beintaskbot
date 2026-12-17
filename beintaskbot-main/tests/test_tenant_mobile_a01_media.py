"""A01 media proof uses synthetic rows, loopback TLS, and no provider network."""
import asyncio
import base64
import hashlib
from html import unescape
import json
import re
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from aiohttp import DummyCookieJar, TCPConnector
from aiohttp.test_utils import TestClient, TestServer
from cryptography.fernet import Fernet

from test_tenant_mobile_a01_login import COOKIE_NAME, EMAIL, ORIGIN, PASSWORD, PREFIX, tls_configs, worker


def test_private_media_and_old_quote_remain_exact_to_current_bearer(worker, monkeypatch, tmp_path):
    app, connect, tenant, foreign = worker
    channel, foreign_channel = str(uuid4()), str(uuid4())
    address = '15550000123@s.whatsapp.net'
    photo, reply, outside, audio = (str(uuid4()) for _ in range(4))
    key = Fernet(Fernet.generate_key())
    monkeypatch.setattr('tenant_connect_transport._fernet', lambda: key)
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED', 'true')

    def seed(conn, company, source, lead, message, kind, minutes, raw, body=''):
        conn.execute("""INSERT INTO saas_crm_messages(id,tenant_id,kommo_lead_id,external_id,
            direction, channel, body, message_type, happened_at, raw)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,now()-(%s*interval '1 minute'),%s::jsonb)""",
            (message, company, lead, 'connect:'+str(uuid4()), 'outgoing' if raw.get('status') else 'incoming',
             'connect:'+source, body, kind, minutes, json.dumps(raw)))

    with connect() as conn:
        for t, c in ((tenant, channel), (foreign, foreign_channel)):
            conn.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,secrets)
              VALUES (%s,'connect','connected',%s)""", (t,key.encrypt(b'{"api_key":"fixture-secret"}')))
            conn.execute("""INSERT INTO saas_connect_channels(tenant_id,connect_channel_id,name,status)
              VALUES (%s,%s,'Fixture','connected')""", (t,c))
            conn.execute("""INSERT INTO saas_connect_conversations
              (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name)
              VALUES (%s,%s,%s,%s,'Synthetic contact')""", (t,c,address,2 if t==tenant else 4))
        seed(conn, tenant, channel, 2, photo, 'image', 40,
             {'externalMessageId':'EXACT_ORIGINAL_123','conversationId':address,
              'fileName':'https://provider.example.invalid/secret?token=secret-filename','privateUrl':'https://provider.example.invalid/secret'}, 'original')
        seed(conn, tenant, channel, 2, reply, 'text', 0,
             {'quotedExternalMessageId':'EXACT_ORIGINAL_123','conversationId':address,'status':'delivered'}, 'reply')
        seed(conn, tenant, channel, 2, audio, 'ptt', 1, {'conversationId':address}, 'voice')
        seed(conn, foreign, foreign_channel, 2, outside, 'image', 42,
             {'conversationId':address,'externalMessageId':'EXACT_ORIGINAL_123'}, 'foreign')
        for minute in range(2,29):
            seed(conn, tenant, channel, 2, str(uuid4()), 'text', minute, {}, 'filler')

    fetched = []
    revoke_next = False

    async def mock_download(item, **_opts):
        fetched.append(item['row']['id'])
        assert item['route']['tenant_id']==tenant and item['route']['channel_id']==channel
        if revoke_next:
            with connect() as conn:
                conn.execute('DELETE FROM saas_a01_mobile_auth WHERE challenge IS NULL')
        return b'fixture-bytes', 'audio/ogg' if item['row']['id']==audio else 'image/png'

    monkeypatch.setattr('tenant_connect_media.download_media', mock_download)

    async def exercise():
        nonlocal revoke_next
        tls_client, tls_server = tls_configs(tmp_path)
        server = TestServer(app, host='127.0.0.1')
        await server.start_server(ssl=tls_server)
        async with TestClient(server, connector=TCPConnector(ssl=tls_client), cookie_jar=DummyCookieJar()) as client:
            verifier = 'W'*64
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            login = await client.post('/api/platform/auth/email/login',json={'email': EMAIL,'password': PASSWORD,'tenant_id':tenant})
            consent = await client.post(PREFIX+'/authorize',data={'challenge':challenge,'state':'V'*48},
                headers={'Origin':ORIGIN,'Cookie':COOKIE_NAME+'='+login.cookies[COOKIE_NAME].value})
            assert consent.status == 200, await consent.text()
            callback = urlsplit(unescape(re.search(r'href="([^"]+)"',await consent.text()).group(1)))
            exchanged = await client.post(PREFIX+'/exchange',
                json={'code':parse_qs(callback.query)['code'][0],'verifier':verifier})
            auth = {'Authorization':'Bearer '+(await exchanged.json())['token']}
            base = PREFIX+'/dialogs/2'
            history = await (await client.get(base+'/history',headers=auth)).json()
            rows = {m['id']:m for m in history['messages']}
            assert photo not in rows and rows[audio]['media_available'] and rows[audio]['kind']=='audio'
            assert rows[reply]['quoted']=={'text':'original','id':photo,'kind':'image'}
            assert rows[reply]['delivery']=='delivered'
            jump = await client.get(base+'/history/quoted/'+reply,headers=auth)
            assert jump.status==200
            jumped = await jump.json()
            assert jumped['anchor_message_id']==photo and jumped['messages'][-1]['id']==photo
            assert 'provider' not in str(jumped) and 'foreign' not in str(jumped) and 'fixture-secret' not in str(jumped)
            route = base+'/media/'
            assert (await client.head(route+photo,headers=auth)).status==204 and not fetched
            assert (await client.get(route+outside,headers=auth)).status==404 and not fetched
            byte = await client.get(route+photo,headers={**auth,'Range':'bytes=0-6'})
            assert byte.status==206 and await byte.read()==b'fixture'
            assert byte.headers['Cache-Control']=='no-store' and fetched==[photo]
            assert 'secret' not in byte.headers['Content-Disposition']
            assert (await client.get(route+photo)).status==401 and fetched==[photo]
            with connect() as conn:
                conn.execute("""UPDATE saas_crm_messages SET raw=raw||'{"message_deleted":true}'::jsonb
                  WHERE tenant_id=%s AND id=%s""", (tenant, photo))
            assert (await client.get(route+photo,headers=auth)).status==404 and fetched==[photo]
            assert (await client.get(base+'/history/quoted/'+reply,headers=auth)).status==404
            revoke_next = True
            lost = await client.get(route+audio,headers=auth)
            assert lost.status==401 and 'fixture-bytes' not in await lost.text()
            assert fetched==[photo,audio]
    asyncio.run(exercise())
