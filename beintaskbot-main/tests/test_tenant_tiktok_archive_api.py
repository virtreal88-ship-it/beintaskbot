"""Archive endpoint is tested in-process; there is no live registration."""
import asyncio
from multidict import MultiDict

from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from tenant_linear_policy import TenantLinearError
import tenant_tiktok_archive_api as archive

TENANT="00000000-0000-4000-8000-000000000101"
SOURCE="00000000-0000-4000-8000-000000000201"
REV="a"*64
SCOPE="c"*64


def test_default_off_and_http_contract(monkeypatch):
    monkeypatch.setenv("TIKTOK_PILOT_ENABLED","1")
    monkeypatch.setenv("TIKTOK_PILOT_TENANT_ID",TENANT)
    monkeypatch.setenv("TIKTOK_PILOT_ACCOUNT_ID",SOURCE)
    monkeypatch.setenv("TIKTOK_STAFF_ENABLED","1")
    monkeypatch.setenv("DIALOG_READ_ACCESS_TIKTOK_TENANTS",TENANT)
    monkeypatch.delenv("TIKTOK_ARCHIVE_READ_ROUTES",raising=False)
    profile={"tenant_id":TENANT,"telegram_id":11,"role":"owner","active":True}
    records=[]

    def member(request,*,owner_only):
        assert not owner_only
        return profile

    def operation(profile,route,kind,kwargs):
        records.append((route,kind,kwargs))
        if kind=="proof":
            return {"source_revision":REV,"archive_scope":SCOPE}
        if kwargs["expected_revision"]!=REV or kwargs["expected_scope"]!=SCOPE:
            raise TenantLinearError("external_route_changed",409)
        if kind=="media":
            return "audio/ogg",b"OggS synthetic"
        return {"messages":[{"message":"8"}],"read_only":True,"can_reply":False}

    monkeypatch.setattr(archive,"operation",operation)
    app=web.Application()
    app.router.add_route("*",archive.ARCHIVE_ENDPOINT,archive.handler(member,"https://crm.example"))
    base=dict(expected_tenant_id=TENANT,expected_user_id="11",inbox="1",channel_id=SOURCE,thread="old")

    async def test():
        async with TestClient(TestServer(app)) as client:
            url=archive.ARCHIVE_ENDPOINT
            paused=await client.get(url,params={**base,"proof":"1"})
            assert paused.status==404 and not records
            monkeypatch.setenv("TIKTOK_ARCHIVE_READ_ROUTES",f"{TENANT}:{SOURCE}")
            for query,status in [
                ({**base,"proof":"1","expected_user_id":"12"},409),
                ({**base,"proof":"1","channel_id":TENANT},404),
                ({**base,"limit":"10"},400),
                ({**base,"expected_route_revision":REV,"expected_archive_scope":SCOPE,"before":"1","after":"2"},400),
                (MultiDict([*base.items(),("proof","1"),("thread","spoof")]),400),
            ]:
                blocked=await client.get(url,params=query)
                assert blocked.status==status
            assert not records
            outside=await client.get(url,params={**base,"proof":"1"},headers={"Origin":"https://other.example"})
            assert outside.status==403 and not records
            post=await client.post(url,params=base)
            assert post.status==405 and not records
            proof=await client.get(url,params={**base,"proof":"1"})
            got=await proof.json()
            assert proof.status==200 and set(got)=={"scope","route_revision","read_window_ms","archive"}
            assert got["route_revision"]==REV and got["read_window_ms"]==15000 and got["scope"]==SCOPE
            missing_scope=await client.get(url,params={**base,"expected_route_revision":REV})
            assert missing_scope.status==400
            stale_scope=await client.get(url,params={**base,"expected_route_revision":REV,"expected_archive_scope":"d"*64})
            assert stale_scope.status==409
            new=await client.get(url,params={**base,"limit":"10","before":"12.5","expected_route_revision":REV,"expected_archive_scope":SCOPE})
            assert new.status==200 and (await new.json())["can_reply"] is False
            assert records[-1][2]=={"limit":10,"before":12.5,"after":None,"expected_revision":REV,"expected_scope":SCOPE}
            old=await client.get(url,params={**base,"media":"8","expected_route_revision":"b"*64,"expected_archive_scope":SCOPE})
            assert old.status==409 and (await old.json())["error"]=="external_route_changed"
            audio=await client.get(url,params={**base,"media":"8","expected_route_revision":REV,"expected_archive_scope":SCOPE})
            assert audio.status==200 and await audio.read()==b"OggS synthetic"
            assert audio.content_type=="audio/ogg" and audio.headers["Cache-Control"]=="private, no-store"
            assert audio.headers["X-Content-Type-Options"]=="nosniff"

    asyncio.run(test())
