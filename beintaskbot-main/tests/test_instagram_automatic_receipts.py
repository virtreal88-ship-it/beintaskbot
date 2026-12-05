import asyncio
import json
from unittest.mock import Mock

import pytest

import tenant_instagram_automatic_receipts as receipts
import tenant_instagram_automatic_worker as worker
from tenant_instagram_work import source_revision

TENANT='11111111-1111-1111-1111-111111111111'
SOURCE='22222222-2222-2222-2222-222222222222'
GENERATION='a'*32
QUERY={'thread':'test-thread','peer':'42','generation':GENERATION,'message_id':'synthetic-inbound',
       'source_id':SOURCE,'source_revision':source_revision(SOURCE,GENERATION,'42'),'ts_us':1,'seen_us':2,'index':0}


@pytest.mark.parametrize(('response_status','payload','result','reason'),[
    (200,{'state':'accepted','provider_id':'internal'},'sent',None),
    (200,{'state':'outside_window'},'skipped','gateway_outside_window'),
    (200,{'state':'stale_trigger'},'skipped','gateway_stale_trigger'),
    (200,{'state':'rejected'},'skipped','gateway_provider_rejected'),
    (200,{'state':'unknown'},'unknown','gateway_receipt_unknown'),
    (200,{'state':'private arbitrary string'},'unknown','gateway_response_invalid'),
    (200,{'state':[]},'unknown','gateway_response_invalid'),
    (200,{'state':'accepted','padding':'X'*20000},'unknown','gateway_response_invalid'),
    (400,{},'skipped','gateway_http_400'),
    (403,{},'skipped','gateway_http_403'),
    (404,{},'skipped','gateway_http_404'),
    (429,{},'skipped','gateway_http_429'),
    (503,{},'unknown','gateway_http_503'),
])
def test_future_dispatch_records_only_fixed_reason(monkeypatch,response_status,payload,result,reason):
    response=Mock(status=response_status)
    response.read.side_effect=lambda limit: json.dumps(payload).encode()[:limit]
    connection=Mock()
    connection.getresponse.return_value=response
    monkeypatch.setattr(worker,'HTTPConnection',lambda *args,**kwargs:connection)
    trace=[]
    assert worker._dispatch('http://gateway/v1/dialogs',{}, {},trace=trace)==result
    assert trace==([reason] if reason else [])
    connection.request.assert_called_once()
    assert connection.request.call_args.args[:2]==('POST','/v1/dialogs?automatic=2')
    connection.close.assert_called_once()


def test_unknown_transport_remains_unknown(monkeypatch):
    connection=Mock()
    connection.getresponse.side_effect=TimeoutError('do-not-disclose')
    monkeypatch.setattr(worker,'HTTPConnection',lambda *args,**kwargs:connection)
    trace=[]
    assert worker._dispatch('http://gateway/v1/dialogs',{}, {},trace=trace)=='unknown'
    assert trace==['gateway_transport_unknown']
    connection.request.assert_called_once()
    connection.close.assert_called_once()


@pytest.mark.parametrize(('code','state','expected'),[
    (200,'rejected','provider_rejected'),(200,'accepted','receipt_accepted'),
    (200,'unknown','receipt_unknown'),(200,'outside_window','unavailable'),
    (403,None,'unavailable'),(404,None,'not_found_or_route_changed'),(503,None,'unavailable'),
    (302,None,'unavailable'),
])
def test_historical_lookup_exact_receipt_only(monkeypatch,code,state,expected):
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    seen=[]
    async def endpoint(request):
        seen.append(request.method)
        assert request.headers['X-Operator-Id']=='0'
        assert request.query=={'thread':'test-thread','generation':GENERATION,'peer':'42',
                               'receipt':receipts.request_id('test-thread',GENERATION,'42','synthetic-inbound')}
        if code==302: return web.Response(status=302,headers={'Location':'/unexpected'})
        return web.json_response({'state':state,'provider_id':'not-returned'},status=code)
    app=web.Application()
    app.router.add_get('/v1/attachment',endpoint)
    monkeypatch.setattr(receipts,'source_for',lambda tenant:SOURCE if tenant==TENANT else None)
    async def exercise():
        async with TestServer(app) as server:
            monkeypatch.setattr(receipts,'target',lambda profile,resource:(
                str(server.make_url('/v1/'+resource)),{'X-Source-Id':SOURCE}))
            assert await receipts.lookup(TENANT,QUERY)==expected
            assert await receipts.lookup(TENANT,{**QUERY,'source_revision':'wrong'})=='unavailable'
            assert await receipts.lookup('wrong-tenant',QUERY)=='unavailable'
    asyncio.run(exercise())
    assert seen==['GET']


@pytest.mark.parametrize('fence',['current','queue-changed','owner-revoked','no-eligible-receipt'])
def test_mcp_publishes_receipt_only_when_exact_proof_survives(monkeypatch,fence):
    from tenant_ai_learning_mcp import _conversation_trace_with_receipt
    import tenant_ai_learning_mcp as mcp
    from tenant_linear_policy import TenantLinearError
    import copy

    output={'items':[{'provider':'instagram','conversation_id':QUERY['thread'],'instagram_automatic_trace':{
        'arrivals':[{'status':'skipped','stop_reason':'gateway_dispatch','ts_us':1,'seen_us':2}]}}]}
    reads=[]
    def read(cfg,args,*,audit=False):
        reads.append(audit)
        if not audit and fence=='owner-revoked':
            raise TenantLinearError('Current OAuth read connection required.',403)
        statements=[] if fence=='no-eligible-receipt' else [QUERY]
        if not audit and fence=='queue-changed':
            statements=[{**QUERY,'message_id':'other-source'}]
        return copy.deepcopy(output),statements
    fetch=Mock()
    async def lookup(*args):
        fetch(*args)
        return 'receipt_accepted'
    monkeypatch.setattr(mcp,'_exact_conversation_trace',read)
    monkeypatch.setattr(receipts,'lookup',lookup)
    cfg={'AI_LEARNING_MCP_TENANT_ID':TENANT}
    if fence=='owner-revoked':
        with pytest.raises(TenantLinearError,match='Current OAuth'):
            asyncio.run(_conversation_trace_with_receipt(cfg,{}))
    else:
        result=asyncio.run(_conversation_trace_with_receipt(cfg,{}))
        arrival=result['items'][0]['instagram_automatic_trace']['arrivals'][0]
        assert arrival['status']=='skipped'  # never relabel skipped as delivered
        assert arrival.get('gateway_receipt')==('receipt_accepted' if fence=='current' else None)
        assert 'synthetic-inbound' not in json.dumps(result)
    assert reads==([True] if fence=='no-eligible-receipt' else [True,False])
    if fence=='no-eligible-receipt':fetch.assert_not_called()
    else:fetch.assert_called_once_with(TENANT,QUERY)


from test_company_model_listing import catalogue
from test_tenant_support_inbox import database,db


@pytest.mark.parametrize('revoke',['before','during','never'])
def test_actual_oauth_fence_without_a_db_transaction_during_receipt(
        db,catalogue,monkeypatch,revoke):
    import tenant_ai_administrator_read as admin
    import tenant_ai_learning_mcp as mcp
    from tenant_linear_policy import TenantLinearError

    _,cfg,_,_=catalogue
    gateway=Mock()
    def exact(cur,client,name,args,*,receipt_queries):
        receipt_queries.append(QUERY)
        return {'items':[{'provider':'instagram','conversation_id':QUERY['thread'],
                          'instagram_automatic_trace':{'arrivals':[{'ts_us':1,'seen_us':2,'status':'skipped'}]}}]}
    monkeypatch.setattr(admin,'read',exact)
    if revoke=='before':
        db.execute("UPDATE saas_ai_learning_mcp_tokens SET revoked_at=now()"); db.commit()
    async def fetch(tenant,query):
        assert not db.transaction
        assert query==QUERY
        gateway()
        if revoke=='during':
            db.execute("UPDATE saas_ai_learning_mcp_tokens SET revoked_at=now()"); db.commit()
        return 'provider_rejected'
    monkeypatch.setattr(receipts,'lookup',fetch)
    if revoke=='never':
        result=asyncio.run(mcp._conversation_trace_with_receipt(cfg,{}))
        assert result['items'][0]['instagram_automatic_trace']['arrivals'][0]['gateway_receipt']=='provider_rejected'
    else:
        with pytest.raises(TenantLinearError,match='Current OAuth read connection required'):
            asyncio.run(mcp._conversation_trace_with_receipt(cfg,{}))
    assert gateway.call_count==(0 if revoke=='before' else 1)
