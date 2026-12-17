"""Synthetic native list parity; all provider/auth inputs stay in-process."""
import asyncio
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

import tenant_mobile_a01_dialog as wa
import tenant_mobile_a01_filters as filters
import tenant_mobile_a01_filter_preferences as preferences
import tenant_mobile_a01_sources as sources
from tenant_dialog_view_preferences import _save_member_preference
from tenant_mobile_a01_login import Denied, ORIGIN, PREFIX, register
from test_tenant_mobile_a01_sources import BEARER, SCOPE, _register
from test_dialog_lifecycle_visibility_pglite import database, db, episodes, readers, A, CA
from test_instagram_work import workspace, STAFF, SOURCE, PEER, GENERATION

OWNER={'tenant_id':A,'telegram_id':11}
STAFF_WA={'tenant_id':A,'telegram_id':33}
SECOND='D'*43


def test_native_wa_server_search_pagination_operator_fence_and_member_preferences(readers,monkeypatch):
    monkeypatch.setenv('BEINONE_A01_LOGIN_ENABLED','true')
    monkeypatch.setenv('BEINONE_A01_LOGIN_GENERATION',SCOPE.generation)
    monkeypatch.setenv('BEINONE_A01_DIALOG_WRITE_ENABLED','true')

    def fake_lock(cur,s,token):
        if s!=SCOPE or token not in {BEARER,SECOND}:
            raise Denied(401)
        return OWNER if token==BEARER else STAFF_WA
    import tenant_mobile_a01_work as work
    for module in (wa,filters,preferences,sources,work):
        monkeypatch.setattr(module,'lock_session',fake_lock)

    readers.execute("""INSERT INTO saas_connect_conversations
        (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
        SELECT %s::uuid,%s::uuid,(17770000000+i)::text||'@s.whatsapp.net',1000+i,
               CASE WHEN i=25 THEN 'Find target off the first page' ELSE 'Synthetic Person' END,
               CURRENT_TIMESTAMP-i*INTERVAL '1 minute'
        FROM generate_series(1,25)i""",(A,CA))
    readers.execute("""INSERT INTO saas_crm_messages
        (id,tenant_id,kommo_lead_id,external_id,channel,direction,body)
        SELECT gen_random_uuid(),%s::uuid,1000+i,'a01-filter-'||i,%s,
               CASE WHEN i=24 THEN 'outgoing' ELSE 'incoming' END,'Fixture'
        FROM generate_series(1,25)i""",(A,'connect:'+CA))
    readers.execute("""INSERT INTO saas_connect_conversations
        (tenant_id,connect_channel_id,conversation_id,lead_id,contact_name,last_message_at)
        VALUES(%s,%s,'123450000000001@g.us',3000,'Synthetic group',now())""",(A,CA))
    readers.execute("""INSERT INTO saas_dialog_workflows
        (tenant_id,channel_id,conversation_id,id,state,operator_id,revision)
        VALUES(%s,%s,'17770000023@s.whatsapp.net',gen_random_uuid(),'accepted',33,1)""",(A,CA))
    with readers.cursor() as cur:
        _save_member_preference(cur,A,11,'dialog_view',{'channel':'connect:'+CA,'agent':'','state':'',
                              'lifecycle':'active','company_age':'all','sources':['connect']})
        _save_member_preference(cur,A,33,'unrelated','unchanged')
    readers.commit()

    app=web.Application()
    register(app,origin=ORIGIN,connect=lambda:readers,browser_source=lambda *_:None)
    async def exercise():
        async with TestClient(TestServer(app)) as client:
            async def get(path,params=None,*,token=BEARER,status=200):
                r=await client.get(PREFIX+path,params=params,headers={'Authorization':'Bearer '+token})
                assert r.status==status,await r.text()
                return await r.json()
            async def patch(data,*,token=BEARER,status=200):
                r=await client.patch(PREFIX+'/dialogs/preferences',json=data,
                                     headers={'Authorization':'Bearer '+token})
                assert r.status==status,await r.text()
                return await r.json()
            catalog=await get('/dialogs/filter-options')
            assert catalog['sources']['whatsapp']['search']=='server'
            assert catalog['sources']['whatsapp']['operator_filter']=='owner'
            assert any(x['id']==CA for x in catalog['sources']['whatsapp']['channels'])
            assert 'new' in catalog['sources']['whatsapp']['lifecycle']
            first=await get('/dialogs',{'lifecycle':'new'})
            assert len(first['dialogs'])==20 and first['next_before']
            assert not any(row['id'] in {'3000','1023','1024','1025'} for row in first['dialogs'])
            second=await get('/dialogs',{'lifecycle':'new','before':first['next_before']})
            remaining={wire['id'] for wire in second['dialogs']}
            assert '1025' in remaining and not remaining.intersection({'1023','1024','3000'})
            assert len({wire['id'] for wire in first['dialogs']+second['dialogs']})==23
            await get('/dialogs',{'lifecycle':'active','before':first['next_before']},status=409)
            await get('/dialogs',{'lifecycle':'new','before':first['next_before']},token=SECOND,status=404)
            matching=await get('/dialogs',{'lifecycle':'new','search':'target off'})
            assert [wire['id'] for wire in matching['dialogs']]==['1025'] and not matching['next_before']
            # A page minted under direct-only results cannot skip rows
            # after the configured feature adds eligible group rows.
            monkeypatch.setenv('BEINONE_A01_GROUP_READ_ENABLED','true')
            await get('/dialogs',{'lifecycle':'new','before':first['next_before']},status=409)
            monkeypatch.delenv('BEINONE_A01_GROUP_READ_ENABLED')
            chosen=await get('/dialogs',{'lifecycle':'active','operator':'33'})
            assert [row['id'] for row in chosen['dialogs']]==['1023']
            assert chosen['dialogs'][0]['read_only'] is True
            await get('/dialogs',{'lifecycle':'active','operator':'33'},token=SECOND,status=403)
            await get('/dialogs',{'lifecycle':'all','offset':'1'},status=400)
            saved=await get('/dialogs/preferences')
            assert saved['revision']=='0' and saved['active_panel']=='whatsapp'
            assert saved['filters_by_panel']['whatsapp']['lifecycle']=='active'
            await patch({'revision':'0','panel':'whatsapp','filters':{'search':'not a preference'}},status=400)
            replacement=await patch({'revision':'0','panel':'whatsapp','filters':{'lifecycle':'new','channel':CA}})
            assert replacement['revision']=='1'
            await patch({'revision':'0','active_panel':None},status=409)
            assert (await get('/dialogs/preferences'))['filters_by_panel']['whatsapp']=={'lifecycle':'new','channel':CA}
            stranger=await get('/dialogs/preferences',token=SECOND)
            assert stranger['revision']=='0' and stranger['active_panel'] is None
            assert (await patch({'revision':'1','active_panel':None}))['revision']=='2'
    asyncio.run(exercise())
    with readers.cursor() as cur:
        cur.execute("SELECT value FROM saas_tenant_workflow_policies WHERE tenant_id=%s AND policy_key='members'",(A,))
        members=cur.fetchone()['value']
        assert members['11']['dialog_view']['lifecycle']=='active'
        assert members['11']['dialog_native_view']['revision']==2
        assert members['33']['unrelated']=='unchanged'


def test_native_instagram_search_and_lifecycle_apply_after_acl_before_page(db,workspace,monkeypatch):
    calls=[]
    def lock(cur,scope,token):
        if token!=BEARER:
            raise Denied(401)
        return STAFF
    monkeypatch.setattr(sources,'lock_session',lock)
    monkeypatch.setattr(filters,'lock_session',lock)
    raw=[]
    for i in range(95):
        raw.append({'id':'mock-ig-'+str(i),'peer':PEER,'last_incoming':'message' if i!=58 else None,
                    'title':'Searchable Needle' if i in (58,59,85) else 'Other contact',
                    'username':'generic','updated':'2026-01-01T00:00:00+00:00','unread':0})
    async def page(session,params):
        assert session==STAFF and params['limit']=='60'
        offset=int(params['offset']);calls.append(offset)
        return {'provider':'instagram','generation':GENERATION,'dialogs':raw[offset:offset+60]}
    monkeypatch.setattr(sources,'_instagram_request',page)

    async def exercise():
        async with TestClient(TestServer(_register(connect=lambda:db))) as client:
            path=PREFIX+'/sources/instagram/dialogs'
            h={'Authorization':'Bearer '+BEARER}
            async def get(params,status=200):
                r=await client.get(path,params=params,headers=h)
                assert r.status==status,await r.text()
                return await r.json()
            defaults={'search':'needle','lifecycle':'new'}
            first=await get(defaults)
            assert len(first['dialogs'])==1 and first['next_before'] and calls==[0]
            assert 'mock-ig-' not in repr(first)
            await get({'search':'different','lifecycle':'new','before':first['next_before']},status=409)
            second=await get({**defaults,'before':first['next_before']})
            assert len(second['dialogs'])==1 and first['dialogs'][0]['row_key']!=second['dialogs'][0]['row_key']
            assert calls==[0,60] and second['next_before'] is None
            assert not (await get({'search':'needle','lifecycle':'completed'}))['dialogs']
    asyncio.run(exercise())
