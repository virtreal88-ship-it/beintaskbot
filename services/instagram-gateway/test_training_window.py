import asyncio
from contextlib import closing

from aiohttp.test_utils import TestClient, TestServer
import pytest

from gateway import create_app
from test_direct import direct, page
import training_window as window


BASE = 1_800_000_000


@pytest.fixture
def snapshot(direct, monkeypatch):
    inbox = direct.inbox
    thread = page(BASE)
    sample = thread['messages']['data'][0]
    tick = [BASE * 1_000_000]
    monkeypatch.setattr(window, 'now_us', lambda:tick[0])
    with closing(inbox.source.connect()) as db, db:
        db.execute("UPDATE direct_training_epoch SET installed_us=?", (tick[0],))
    thread['messages']['data'] = []
    inbox.save_page(None,[thread],None,{'42'})
    route = inbox.read_scope(thread['id'])
    proof = {k:route[k] for k in ('peer','generation')}

    def save(*rows, seen=8):
        tick[0] = int((BASE + seen) * 1_000_000)
        thread['messages']['data'] = [{**sample,'id':mid,'created_time':BASE + sec,
            'message':body,'from':{'id':sender}} for mid,sec,body,sender in rows]
        inbox.save_page(None,[thread],None,{'42'})

    def read(start=3, end=12, now=20, route=proof):
        tick[0] = int((BASE + now) * 1_000_000)
        return window.read(inbox,thread['id'],route,int((BASE + start) * 1_000_000),
                           int((BASE + end) * 1_000_000))

    return inbox, thread['id'], proof, tick, save, read


def test_verified_chronology_keeps_first_observation_and_no_backfill(snapshot):
    _, _, _, _, save, read = snapshot
    save(('pre',2,'old','7'), ('in',5,'question','7'), ('out',6,'answer','42'))
    save(('out',6,'answer','42'), ('late',7,'not durable at click','7'), seen=18)
    result = read()
    assert [m['id'] for m in result['messages']] == ['in','out']
    assert [m['direction'] for m in result['messages']] == ['incoming','outgoing']
    assert all(m['first_seen_us'] == (BASE+8)*1_000_000 for m in result['messages'])
    assert set(result) == {'provider','account_id','peer','generation','thread','accepted_us','cutoff_us','messages'}


@pytest.mark.parametrize('start,end,stamp', [(3,12,3), (3.5,12,3), (3,6.5,6)])
def test_provider_rounded_boundary_fails_closed(snapshot,start,end,stamp):
    _, _, _, _, save, read = snapshot
    save(('tie',stamp,'boundary','7'), seen=6.2 if stamp==6 else 5)
    with pytest.raises(RuntimeError):
        read(start,end)


@pytest.mark.parametrize('scenario',['unknown','media','legacy','not_final','changed','pending','over_rows','over_bytes'])
def test_incomplete_window_has_no_partial_payload(snapshot,monkeypatch,scenario):
    inbox, thread, _, _, save, read = snapshot
    first = ('in',5,'question','7')
    second = ('another',6,'answer','42')
    if scenario=='legacy':
        with closing(inbox.source.connect()) as db, db:
            db.execute("INSERT INTO messages VALUES(?,?,?,'incoming','text','historical',?)",
                       (thread,'old','7',(BASE+5)*1_000_000))
    elif scenario=='not_final':
        monkeypatch.setattr(window,'finalize',lambda *a:None)
        save(first)
    elif scenario=='pending':
        with closing(inbox.source.connect()) as db, db:
            db.execute("INSERT INTO direct_pending_messages(peer,mid,stamp,item) VALUES(?,?,?,?)",
                       ('7','pending',(BASE+6)*1000,'{}'))
    elif scenario=='changed':
        save(first)
        save(('in',5,'edited later','7'), seen=18)
    elif scenario=='over_rows':
        monkeypatch.setattr(window,'MAX_MESSAGES',1)
        save(first,second)
    elif scenario=='over_bytes':
        monkeypatch.setattr(window,'MAX_BYTES',2)
        save(first)
    elif scenario=='unknown':
        save(first,('bad',6,'unknown','999'))
    elif scenario=='media':
        save(first,('bad',6,'','7'))
    with pytest.raises(RuntimeError):
        read()


def test_exact_route_and_private_http_boundary(direct,snapshot,monkeypatch):
    from direct import Direct
    async def no_poll(self,app):
        yield
    monkeypatch.setattr(Direct,'poll',no_poll)
    _, thread, proof, tick, save, _ = snapshot
    save(('in',5,'question','7'))
    tick[0] = (BASE+20)*1_000_000
    async def run():
        app=create_app(direct.provider,'t'*48,'tenant','source')
        params={**proof,'thread':thread,'accepted_us':str((BASE+3)*1_000_000),
                'cutoff_us':str((BASE+12)*1_000_000)}
        headers={'Authorization':'Bearer '+'t'*48, 'X-Tenant-Id':'tenant',
                 'X-Source-Id':'source','X-Operator-Id':'0'}
        async with TestClient(TestServer(app)) as client:
            url='/v1/training-window'
            for bad in ({}, {**headers,'X-Operator-Id':'17'}, {**headers,'X-Source-Id':'other'}):
                assert (await client.get(url,params=params,headers=bad)).status==403
            for bad in ({'peer':'8'}, {'generation':'0'*32}, {'thread':'other'}):
                assert (await client.get(url,params={**params,**bad},headers=headers)).status==404
            res=await client.get(url,params=params,headers=headers)
            assert res.status==200 and res.headers['Cache-Control']=='no-store'
            assert [m['id'] for m in (await res.json())['messages']]==['in']
    asyncio.run(run())


def test_acknowledged_send_requires_provider_timestamp_by_cutoff(snapshot,monkeypatch):
    inbox, thread, _, _, save, read = snapshot
    monkeypatch.setattr('direct_store.time.time',lambda:BASE+5)
    inbox.accepted('fixture-request',thread,'out','42','answer')
    with pytest.raises(RuntimeError):
        read()
    save(('out',5,'answer','42'),seen=18)
    with pytest.raises(RuntimeError):
        read()
    assert [m['id'] for m in read(end=19)['messages']]==['out']


@pytest.mark.parametrize('kind,expected',[
    ('staff','operator'), ('agent','ai'), ('no_receipt','unverified'),
    ('duplicate','unverified'), ('mismatched_body','unverified'),
])
def test_outgoing_role_requires_unique_matching_receipt_observed_before_cutoff(snapshot,monkeypatch,kind,expected):
    import uuid

    inbox,thread,proof,_,save,read=snapshot
    monkeypatch.setattr('direct_store.time.time',lambda:BASE+6)
    save(('in',5,'question','7'))
    request=str(uuid.uuid4())
    body='different authorized text' if kind=='mismatched_body' else 'answer'
    if kind!='no_receipt':
        actor='0' if kind=='agent' else '17'
        assert inbox.reserve_send(request,actor,thread,body,proof)[0] is True
    inbox.accepted(request,thread,'out','42',body)
    save(('out',6,'answer','42'),seen=8)
    if kind=='duplicate':
        with closing(inbox.source.connect()) as db, db:
            db.execute("""INSERT INTO sends SELECT ?,actor,thread,fingerprint,state,provider_id FROM sends WHERE request=?""",
                       (str(uuid.uuid4()),request))
    rows=read()['messages']
    assert [r['role'] for r in rows]==['customer',expected]
