"""Real local WebSockets and synthetic PCM; no microphones/provider calls."""
import asyncio
import threading
from unittest.mock import Mock
import pytest
from aiohttp import WSMsgType,web
from aiohttp.test_utils import TestClient,TestServer
from tenant_linear_policy import TenantLinearError
import tenant_call_sources as sources
from tenant_call_sources_api import handler


@pytest.fixture(autouse=True)
def diagnostic_sink(monkeypatch):
    import tenant_call_sources_api as api
    saved=[]
    monkeypatch.setattr(api,'save_relay',lambda *args:saved.append(args))
    return saved


def test_relay_identity_origin_pcm_and_live_permission_revocation(monkeypatch, diagnostic_sink):
    async def run():
        tenant='00000000-0000-0000-0000-000000000001';call='00000000-0000-0000-0000-000000000002'
        gateway='00000000-0000-0000-0000-000000000003';nonce='00000000-0000-0000-0000-000000000004'
        profile={'tenant_id':tenant,'telegram_id':11};revoked=False;connections=[]
        arrivals=[]
        checking=threading.Event();finish_check=threading.Event()
        loop_thread=threading.get_ident()
        block_recheck=False
        def member(_):
            if block_recheck:
                assert threading.get_ident()!=loop_thread
                checking.set()
                assert finish_check.wait(4)
            return profile
        async def engine(request):
            assert request.headers.get('Authorization')=='Bearer '+('x'*48)
            assert not request.headers.get('Cookie') and not request.headers.get('Origin')
            connections.append(request.path)
            socket=web.WebSocketResponse(max_msg_size=6400);await socket.prepare(request)
            async for message in socket:
                if message.type!=WSMsgType.BINARY:break
                arrivals.append((asyncio.get_running_loop().time(),len(message.data)))
                await socket.send_bytes(message.data)
            return socket
        private=web.Application();private.router.add_get('/v1/sources/{source}/audio/{provider}/{call}',engine)
        async with TestServer(private) as upstream:
            monkeypatch.setattr(sources,'service',lambda:(str(upstream.make_url('')).rstrip('/'),'x'*48))
            def authority(p,c,n):
                if revoked or p!=profile or c!=call or n!=nonce:raise TenantLinearError('call_audio_denied',403)
                return gateway,'provider-synthetic',call
            monkeypatch.setattr(sources,'audio_authority',authority)
            app=web.Application();app.router.add_get('/calls/{call_id}/audio',handler(member,'https://app.invalid',Mock(),'audio'))
            async with TestClient(TestServer(app)) as client:
                url=f'/calls/{call}/audio?expected_tenant_id={tenant}&expected_user_id=11&request_id={nonce}'
                response=await client.get(url,headers={'Origin':'https://other.invalid'});assert response.status==403 and not connections
                response=await client.get(url.replace(nonce,'invalid'),headers={'Origin':'https://app.invalid'});assert response.status==403 and not connections
                async with client.ws_connect(url,headers={'Origin':'https://app.invalid'}) as socket:
                    raw=bytes([0,64,0,192])*100
                    await socket.send_bytes(raw)
                    message=await asyncio.wait_for(socket.receive(),2)
                    assert message.type==WSMsgType.BINARY and message.data==raw
                    # Browser releases more than two seconds of delayed PCM.
                    burst = [bytes([i])*1920 for i in range(40)]
                    for frame in burst:
                        await socket.send_bytes(frame)
                    for frame in burst:
                        echo = await asyncio.wait_for(socket.receive(),3)
                        assert echo.type == WSMsgType.BINARY and echo.data == frame
                    for end,_ in arrivals:
                        assert sum(size for at,size in arrivals if end-1 < at <= end) <= 65536
                    block_recheck=True
                    try:
                        assert await asyncio.to_thread(checking.wait,5)
                        await socket.send_bytes(raw)
                        message=await asyncio.wait_for(socket.receive(),2)
                        assert message.type==WSMsgType.BINARY and message.data==raw
                        revoked=True
                    finally:
                        finish_check.set()
                    ended=await asyncio.wait_for(socket.receive(),5)
                    assert ended.type in {WSMsgType.CLOSE,WSMsgType.CLOSED}
                assert connections==[f'/v1/sources/{gateway}/audio/provider-synthetic/{call}']
        assert len(diagnostic_sink)==1
        saved_profile,authority,saved_nonce,evidence=diagnostic_sink[0]
        assert saved_profile==profile and authority==(gateway,'provider-synthetic',call) and saved_nonce==nonce
        assert evidence['code']=='authority_denied'
        assert evidence['browser_to_worker']['frames']==evidence['engine_to_worker']['frames']==42
        from tenant_call_diagnostics import checked
        assert checked(evidence,'relay')==evidence
    asyncio.run(run())


def test_prebrowser_provider_backlog_hits_existing_rate_guard_safely(monkeypatch):
    """Reproduce the old ordering: 3 seconds PCM queued before browser readiness.

    Keep this guard. Engine now starts the provider only after browser PCM, so
    this initial burst cannot accumulate during command/poll/auth round trips.
    """
    async def run():
        tenant='00000000-0000-0000-0000-000000000001';call='00000000-0000-0000-0000-000000000002'
        profile={'tenant_id':tenant,'telegram_id':11};logger=Mock()
        async def engine(request):
            socket=web.WebSocketResponse();await socket.prepare(request)
            for _ in range(50):await socket.send_bytes(bytes(1920))
            async for _ in socket:pass
            return socket
        private=web.Application();private.router.add_get('/v1/sources/g/audio/p/{call}',engine)
        async with TestServer(private) as upstream:
            monkeypatch.setattr(sources,'service',lambda:(str(upstream.make_url('')).rstrip('/'),'x'*48))
            monkeypatch.setattr(sources,'audio_authority',lambda *a:('g','p',call))
            app=web.Application();app.router.add_get('/calls/{call_id}/audio',handler(lambda _:profile,'https://app.invalid',logger,'audio'))
            async with TestClient(TestServer(app)) as client:
                url=f'/calls/{call}/audio?expected_tenant_id={tenant}&expected_user_id=11&request_id=synthetic'
                async with client.ws_connect(url,headers={'Origin':'https://app.invalid'}) as socket:
                    while True:
                        message=await asyncio.wait_for(socket.receive(),3)
                        if message.type!=WSMsgType.BINARY:break
                logger.info.assert_any_call(
                    'call_audio_relay_end stage=stream code=%s input_received=%s output_received=%s',
                    'provider_rate_limit',False,True)
    asyncio.run(run())


def test_close_evidence_never_exposes_exception_or_unknown_peer_code():
    from tenant_call_sources_api import close_evidence
    for code,error,expected in [
        (1006,asyncio.TimeoutError('secret upstream detail'),(1006,'timeout')),
        (1006,ConnectionResetError('secret'),(1006,'connection_lost')),
        (1000,None,(1000,'none')),
        (4001,None,(4001,'none')),  # bounded client transport buffer overflow
        (4123,RuntimeError('secret'),(0,'transport_error')),
        (None,None,(0,'none')),
    ]:
        socket=Mock(close_code=code);socket.exception.return_value=error
        assert close_evidence(socket)==expected


def test_managed_relay_carries_pcm_past_old_cutoff_and_closes_at_bound(monkeypatch):
    import tenant_call_sources_api as api

    async def run():
        tenant='00000000-0000-0000-0000-000000000001'
        call='00000000-0000-0000-0000-000000000002'
        profile={'tenant_id':tenant,'telegram_id':11};logger=Mock()
        started=asyncio.Event()
        scale=.0005  # Scale only the relay deadline, not I/O or auth rechecks.
        seen=[]
        async def accelerated(tasks,*,timeout,return_when):
            seen.append(timeout)
            started.set()
            return await asyncio.wait(tasks,timeout=timeout*scale,return_when=return_when)
        monkeypatch.setattr(api,'_wait_relay_tasks',accelerated)
        async def engine(request):
            socket=web.WebSocketResponse();await socket.prepare(request)
            async for message in socket:
                if message.type!=WSMsgType.BINARY:break
                await socket.send_bytes(message.data)
            return socket

        private=web.Application();private.router.add_get('/v1/sources/g/audio/p/{call}',engine)
        async with TestServer(private) as upstream:
            monkeypatch.setattr(sources,'service',lambda:(str(upstream.make_url('')).rstrip('/'),'x'*48))
            monkeypatch.setattr(sources,'audio_authority',lambda *a:('g','p',call))
            app=web.Application();app.router.add_get('/calls/{call_id}/audio',handler(lambda _:profile,'https://app.invalid',logger,'audio'))
            async with TestClient(TestServer(app)) as client:
                url=f'/calls/{call}/audio?expected_tenant_id={tenant}&expected_user_id=11&request_id=synthetic'
                async with client.ws_connect(url,headers={'Origin':'https://app.invalid'}) as socket:
                    await asyncio.wait_for(started.wait(),1)
                    for delay,value in ((0,12),(1850*scale,34)):
                        await asyncio.sleep(delay)
                        raw=bytes([0,value,0,192])*100
                        await socket.send_bytes(raw)
                        message=await asyncio.wait_for(socket.receive(),1)
                        assert message.type==WSMsgType.BINARY and message.data==raw
                    ended=await asyncio.wait_for(socket.receive(),3)
                    assert ended.type in {WSMsgType.CLOSE,WSMsgType.CLOSED}
        assert seen==[3610]
        logger.info.assert_any_call(
            'call_audio_relay_end stage=stream code=%s input_received=%s output_received=%s',
            'duration_limit',True,True)
    asyncio.run(run())


def test_31_minutes_of_microphone_audio_with_recurring_network_stalls(monkeypatch):
    from collections import deque
    from tenant_call_sources_api import MicrophonePacer

    async def run():
        now = 0.0
        async def sleep(delay):
            nonlocal now
            now += delay + 0.000001

        monkeypatch.setattr(asyncio, 'sleep', sleep)
        pacer = MicrophonePacer(lambda: now)
        window = deque()
        # 20 ms per PCM frame, with 1.82 s of audio delayed every two minutes.
        for frame in range(31 * 60 * 50):
            captured = frame / 50
            resumed = (frame // 6000) * 120 + 1.82
            now = max(now, captured, resumed)
            await pacer.consume(640)
            while window and window[0] <= now - 1:
                window.popleft()
            window.append(now)
            assert len(window) * 640 <= 65536
        assert 1859 < now < 1861

    asyncio.run(run())
