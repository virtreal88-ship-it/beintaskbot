import json
import pytest
from test_tenant_support_inbox import database,db,A,B,CA,CB
from tenant_operator_dialogs import _attach_verified_phone,_fold_verified_splits,_message


def test_media_version_is_safe_and_changes_only_with_source_identity():
    base={'id':'row','channel':'connect:'+CA,'direction':'incoming','message_type':'audio','raw':{'mediaId':'one','url':'https://private.invalid','voice_transcription':{'status':'failed'}}}
    first=_message(base);second=_message({**base,'raw':{**base['raw'],'voice_transcription':{'status':'completed'}}})
    assert first['media_version']==second['media_version'] and len(first['media_version'])==64
    assert first['media_version']!=_message({**base,'raw':{'mediaId':'two'}})['media_version']
    assert 'private.invalid' not in json.dumps(first) and 'raw' not in first


@pytest.mark.parametrize('phones,expected',[([],''),(['994500001234@s.whatsapp.net'],'+994500001234'),(['994500001234@s.whatsapp.net','994500005678@s.whatsapp.net'],'')])
def test_only_unique_verified_channel_scoped_phone_alias_is_used(db,phones,expected):
    db.execute('CREATE TABLE IF NOT EXISTS saas_connect_direct_identities(tenant_id UUID,connect_channel_id UUID,identity_key TEXT,canonical_conversation_id TEXT)')
    lid='123456789012345@lid'
    for tenant,channel in ((A,CA),(B,CB)):
        db.execute("INSERT INTO saas_connect_channels(tenant_id,connect_channel_id) VALUES(%s::uuid,%s::uuid) ON CONFLICT DO NOTHING",(tenant,channel))
        db.execute("INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id) VALUES(%s::uuid,%s::uuid,%s) ON CONFLICT DO NOTHING",(tenant,channel,lid))
    for key in phones:db.execute('INSERT INTO saas_connect_direct_identities(tenant_id,connect_channel_id,identity_key,canonical_conversation_id) VALUES(%s::uuid,%s::uuid,%s,%s)',(A,CA,key,lid))
    db.execute('INSERT INTO saas_connect_direct_identities(tenant_id,connect_channel_id,identity_key,canonical_conversation_id) VALUES(%s::uuid,%s::uuid,%s,%s)',(B,CB,'994500009999@s.whatsapp.net',lid));db.commit()
    dialog={'channel_id':CA,'conversation_id':lid,'phone':'','customer_kind':'contact'}
    with db.cursor() as cur:_attach_verified_phone(cur,A,dialog)
    assert dialog['phone']==expected
    assert '123456789012345' not in dialog['phone']


def test_verified_split_keeps_exact_routes_and_rejects_later_contradiction(db):
    lid, jid = '123456789012345@lid', '994500001234@s.whatsapp.net'
    for channel in (CA,CB):
        db.execute('INSERT INTO saas_connect_channels(tenant_id,connect_channel_id) VALUES(%s,%s) ON CONFLICT DO NOTHING',(A,channel))
        for conversation in (lid,jid):
            db.execute("""INSERT INTO saas_connect_conversations(tenant_id,connect_channel_id,conversation_id,conversation_kind)
                VALUES(%s,%s,%s,'contact') ON CONFLICT DO NOTHING""",(A,channel,conversation))
    evidence = {'directIdentity':{'jid':jid,'lid':lid},'pair_matches_conversation':True,
                'originalConversationId':lid,'canonicalConversationId':lid}
    db.execute("""INSERT INTO saas_connect_identity_conflicts
        (tenant_id,connect_channel_id,conversation_id,event_id,evidence) VALUES(%s,%s,%s,'first',%s::jsonb)""",
        (A,CA,lid,json.dumps(evidence)))
    def row(channel, conversation, lead, operator):
        return {'provider':'connect','channel_id':channel,'conversation_id':conversation,'lead_id':lead,'phone':'',
                'customer_kind':'contact','lifecycle':{'state':'accepted','operator_id':operator}}
    rows = [row(CA,lid,11,101),row(CA,jid,12,102),row(CB,jid,13,103)]
    with db.cursor() as cur:
        folded = _fold_verified_splits(cur,A,list(rows))
        assert [row['lead_id'] for row in folded] == [11,13]
        assert [(r['lead_id'],r['lifecycle']['operator_id']) for r in folded[0]['verified_split_routes']] == [(12,102),(11,101)]
        assert _fold_verified_splits(cur,A,[rows[0],rows[2]]) == [rows[0],rows[2]]
        dialog = rows[0].copy()
        _attach_verified_phone(cur,A,dialog)
        assert dialog['verified_split_phone'] == '+994500001234'
        assert dialog['contact_identity_conflict'] is True
        evidence['directIdentity']['jid'] = '994500005678@s.whatsapp.net'
        cur.execute("""INSERT INTO saas_connect_identity_conflict_events
            (tenant_id,connect_channel_id,conversation_id,event_id,evidence) VALUES(%s,%s,%s,'second',%s::jsonb)""",
            (A,CA,lid,json.dumps(evidence)))
        assert _fold_verified_splits(cur,A,list(rows)) == rows
        dialog = rows[0].copy()
        _attach_verified_phone(cur,A,dialog)
        assert 'verified_split_phone' not in dialog and dialog['phone'] == ''
