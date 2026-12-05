import tenant_ai_administrator_read as admin
import tenant_ai_agent_key_policy as keys
import tenant_instagram_automatic_queue as queue

TENANT='11111111-1111-1111-1111-111111111111'
SOURCE='22222222-2222-2222-2222-222222222222'
EPOCH='33333333-3333-3333-3333-333333333333'
STATE={'provider':'instagram','conversation_id':'exact-thread','channel_id':'exact-revision','agent_id':None}

class Cursor:
    def __init__(self,role='owner'):
        self.calls=[]
        self.role=role
    def execute(self,sql,params=()):
        self.calls.append((sql,params))
    def fetchone(self):
        sql=self.calls[-1][0]
        if 'SELECT role' in sql:
            return {'role':self.role}
        if 'to_regclass' in sql:
            return {'relation':True,'ready':True}
        return {'model':'gpt-test'}
    def fetchall(self):
        if 'jsonb_build_object' in self.calls[-1][0]:
            return [{'item':dict(STATE)}]
        return [{'status':'skipped','ts_us':42,'seen_us':55,'model_started':False,'stop_reason':'history_incoming_changed','message_id':'not-returned'}]

def test_exact_owner_projection(monkeypatch):
    monkeypatch.setattr(queue,'scope',lambda:(TENANT,SOURCE,EPOCH))
    monkeypatch.setattr(keys,'platform_key_ready',lambda *a:True)
    monkeypatch.setattr(keys,'platform_model_allowed',lambda *a:True)
    monkeypatch.setattr(keys,'platform_token_limit',lambda *a:900)
    cfg={'AI_LEARNING_MCP_TENANT_ID':TENANT,'granted_scopes':[admin.READ_SCOPE],'actor_id':11}
    cur=Cursor()
    # The ordinary list continues to use its original single data query.
    assert 'instagram_automatic_trace' not in admin.read(cur,cfg,'conversation_states_read',{})['items'][0]
    assert len(cur.calls)==2
    out=admin.read(cur,cfg,'conversation_states_read',{'id':'exact-thread','channel_id':'exact-revision'})['items'][0]['instagram_automatic_trace']
    assert cur.calls[-2][1]==(TENANT,SOURCE,EPOCH,'exact-thread','exact-revision')
    assert out=={'queue_status':'found','arrivals':[{'status':'skipped','ts_us':42,'seen_us':55,'model_started':False,
                                               'stop_reason':'history_incoming_changed'}],
                 'current_platform_cap_blocks_worker':True}
    assert admin._instagram_automatic_trace(Cursor(),'another-tenant',11,STATE)=={'queue_status':'worker_inactive'}

    denied=Cursor('operator')
    assert admin._instagram_automatic_trace(denied,TENANT,12,STATE)=={'queue_status':'owner_required'}
    assert len(denied.calls)==1


def test_historical_owner_sidecar_serves_only_one_unclassified_attempt(monkeypatch):
    import json
    monkeypatch.setattr(queue,'scope',lambda:(TENANT,SOURCE,EPOCH))

    class Historical(Cursor):
        def fetchall(self):
            if 'jsonb_build_object' in self.calls[-1][0]:
                return [{'item':dict(STATE)}]
            row={'status':'skipped','stop_reason':'gateway_dispatch','model_started':True,
                 'thread':'exact-thread','source_id':SOURCE,'source_revision':'exact-revision',
                 'generation':'a'*32,'peer':'42','message_id':'private-receipt-context'}
            return [{**row,'ts_us':198,'seen_us':199},
                    {**row,'ts_us':196,'seen_us':197}]

    cfg={'AI_LEARNING_MCP_TENANT_ID':TENANT,'granted_scopes':[admin.READ_SCOPE],'actor_id':11}
    captured=[]
    result=admin.read(Historical(),cfg,'conversation_states_read',
                      {'id':'exact-thread','channel_id':'exact-revision'},receipt_queries=captured)
    assert len(captured)==1 and captured[0]['ts_us']==198
    assert captured[0]['message_id']=='private-receipt-context'
    assert 'private-receipt-context' not in json.dumps(result)
    denied=[]
    assert admin._instagram_automatic_trace(Historical('operator'),TENANT,12,STATE,denied)=={'queue_status':'owner_required'}
    assert denied==[]
