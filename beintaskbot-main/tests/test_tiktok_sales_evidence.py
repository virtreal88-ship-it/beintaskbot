import pytest

from tenant_linear_policy import TenantLinearError
from tenant_tiktok_sales_evidence import validate


ROUTE={'provider':'tiktok','channel_id':'00000000-0000-4000-8000-000000000001',
       'conversation_id':'exact-thread','lead_id':0}
WIRE={'thread':'exact-thread','peer':'exact-peer','generation':'a'*32,'operator':'11',
      'revision':4,'incoming_id':'latest','incoming_us':110,'first_seen_us':130,'digest':'b'*64}


def test_atomic_tiktok_sale_proof_binds_current_peer_actor_revision_and_message():
    evidence=validate({'telegram_id':11},ROUTE,WIRE)
    assert evidence['state']=='accepted' and evidence['actor']==11
    assert evidence['message']=={'id':'latest','external':'latest','direction':'incoming','digest':'b'*64}
    assert evidence['revision']==evidence['proof']['source_revision']+':4'
    assert evidence['proof']['peer_id']=='exact-peer'
    changed=validate({'telegram_id':11},ROUTE,{**WIRE,'generation':'c'*32})
    assert changed['revision']!=evidence['revision']


@pytest.mark.parametrize('mutation',[
    {'thread':'different-thread'}, {'operator':'12'}, {'revision':True},
    {'incoming_id':'\x00'}, {'first_seen_us':109}, {'first_seen_us':True},
    {'digest':'fake'}, {'body':'private details'},
])
def test_atomic_tiktok_sale_proof_rejects_missing_identity_and_incomplete_history(mutation):
    with pytest.raises(TenantLinearError):
        validate({'telegram_id':11},ROUTE,{**WIRE,**mutation})
