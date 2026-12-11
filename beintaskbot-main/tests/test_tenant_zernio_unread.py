import asyncio
from dataclasses import replace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer

from test_tenant_zernio_staff_access import setup,db,database,_auth,_actor
from test_tenant_zernio_projection import event,deliver,consume
from test_tenant_zernio_direct_actions import config,ORIGIN
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import staff_list_dialogs,staff_history
from tenant_zernio_unread import mark,counts,route,ENDPOINT


def test_unread_is_per_employee_and_only_advances_to_displayed_message(setup):
    board,receiver,_=setup
    scope=(*receiver.scope[:2],receiver.account_id,receiver.incarnation)
    with board.cursor() as cur:
        rows=staff_list_dialogs(cur,_auth(31),receiver)['dialogs']
        unread=next(row for row in rows if row['thread']=='new')
        assert unread['unread_count']==1
        assert unread['unread_message_id']
        assert unread['unread_message_at']
        assert [row['thread'] for row in staff_list_dialogs(cur,_auth(31),receiver,queue='active')['dialogs']]==['assigned']
        assert [row['thread'] for row in staff_list_dialogs(cur,_auth(31),receiver,queue='completed')['dialogs']]==['closed']
        revision=_actor(cur,receiver,31).revision('new')
        first=staff_history(cur,_auth(31),receiver,'new',expected_revision=revision)['messages'][-1]['message']
        assert mark(cur,_auth(31),receiver,'new',revision,first,staff_enabled=True)['unread_count']==0
        assert counts(cur,scope,32,['new'])=={'new':1}
        # New webhook evidence after the displayed snapshot must stay unread.
        assert deliver(cur,receiver.incarnation,event(seq=100,native='later',external='later-provider',thread='new'))=='accepted'
        consume(cur,receiver.incarnation)
        assert counts(cur,scope,31,['new'])=={'new':1}
        assert mark(cur,_auth(31),receiver,'new',revision,first,staff_enabled=True)['unread_count']==1
        assert mark(cur,_auth(31),receiver,'new',revision,'later',staff_enabled=True)['unread_count']==0
        assert counts(cur,scope,32,['new'])=={'new':2}
        assert deliver(cur,receiver.incarnation,event('message.sent',seq=101,native='outgoing',external='outgoing-provider',thread='new'))=='accepted'
        consume(cur,receiver.incarnation)
        assert counts(cur,scope,31,['new'])=={}
        assert counts(cur,scope,32,['new'])=={'new':2},'outgoing replies never increment unread'
        rows=staff_list_dialogs(cur,_auth(32),receiver)['dialogs']
        assert next(row for row in rows if row['thread']=='new')['unread_message_id']=='later'

        for who,target,proof in [(_auth(31),'assigned',revision),(_auth(33),'assigned',_actor(cur,receiver,33).revision('assigned'))]:
            with pytest.raises(TenantLinearError):mark(cur,who,receiver,target,proof,first,staff_enabled=True)
        with pytest.raises(TenantLinearError):mark(cur,_auth(31),receiver,'new','0'*64,first,staff_enabled=True)
        with pytest.raises(TenantLinearError):mark(cur,_auth(31),receiver,'new',revision,'guessed',staff_enabled=True)
        with pytest.raises(TenantLinearError):mark(cur,_auth(31),replace(receiver,incarnation='00000000-0000-0000-0000-000000000001'),'new',revision,first,staff_enabled=True)


def test_read_http_rechecks_origin_identity_scope_and_read_only_get(setup):
    board,receiver,_=setup
    env={**config(receiver.incarnation),'ZERNIO_TIKTOK_STAFF_READ_ENABLED':'1'}
    with board.cursor() as cur:
        revision=_actor(cur,receiver,31).revision('new')
        message=staff_history(cur,_auth(31),receiver,'new',expected_revision=revision)['messages'][-1]['message']
        assert board.execute('SELECT * FROM saas_zernio_tiktok_dialog_reads')==[]
    board.commit()
    async def exercise():
        app=web.Application();app.router.add_route(*route(member=lambda *a,**k:_auth(31),canonical_origin=ORIGIN,connection=lambda:board,env=env))
        body={'expected_tenant_id':receiver.tenant_id,'expected_user_id':'31','channel_id':receiver.source_id,
              'thread':'new','expected_source_revision':revision,'message_id':message}
        async with TestClient(TestServer(app)) as client:
            assert (await client.post(ENDPOINT,json=body)).status==403
            headers={'Origin':ORIGIN}
            assert (await client.post(ENDPOINT,json={**body,'expected_user_id':'32'},headers=headers)).status>=400
            assert (await client.post(ENDPOINT,json={**body,'expected_tenant_id':'00000000-0000-0000-0000-000000000102'},headers=headers)).status>=400
            result=await client.post(ENDPOINT,json=body,headers=headers)
            assert result.status==200
            assert await result.json()=={'message_id':message,'unread_count':0}
    asyncio.run(exercise())
