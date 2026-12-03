import asyncio
from unittest.mock import Mock
from uuid import uuid4

import pytest

import tenant_dialog_reply_draft as review
from tenant_ai_agents_policy import agent
from tenant_ai_agents_store import _scopes_overlap
from tenant_ai_source_scope import matching_scope
from tenant_linear_policy import TenantLinearError


def test_all_channels_matches_only_verified_adapter_sources():
    scopes=agent({'scopes':[{'provider':'all_channels'},{'provider':'connect','channel_id':'wa1','allow_group_messages':True}]})['scopes']
    for provider,channel in (('connect','wa2'),('tiktok','future'),('operator_widget','site2'),('kommo','telegram')):
        assert matching_scope(scopes,provider,channel)['channel_id']==channel
    assert not matching_scope(scopes,'unknown','anything')
    assert not matching_scope(scopes,'tiktok','')
    assert matching_scope(scopes,'connect','wa1',group=True)
    assert not matching_scope(scopes,'connect','wa2',group=True)
    assert _scopes_overlap(scopes,[{'provider':'tiktok','channel_id':'other-account'}])
    assert not matching_scope([{'provider':'connect','channel_id':'wa1'}],'connect','wa2')


def test_live_stage_rule_only_when_deal_exists():
    rules=[{'provider':'all_channels'},{'provider':'kommo','channel_id':'web',
             'pipeline_id':'1','stage_id':'open','instructions':'Stage fact'}]
    assert matching_scope(rules,'kommo','web',pipeline='1',stage='open')['instructions']=='Stage fact'
    assert matching_scope(rules,'kommo','web')['instructions']==''
    assert matching_scope(rules,'kommo','web',pipeline='1',stage='other') is None


@pytest.mark.parametrize('provider',['connect','kommo','operator_widget'])
def test_crm_review_uses_only_normal_route_and_never_sends(monkeypatch,provider):
    dialog={'provider':provider,'lead_id':31,'channel_id':'source','conversation_id':'chat','can_send':True}
    customer={'id':'incoming','direction':'incoming','body':'test','message_type':'text'}
    get_history=Mock(return_value={'dialog':dialog,'messages':[customer]})
    model=Mock(return_value={'text':'Editable proposal'})
    monkeypatch.setattr('tenant_operator_dialogs.history',get_history)
    monkeypatch.setattr('tenant_tiktok_ai_draft.generate_for_route',model)
    member={'tenant_id':str(uuid4()),'telegram_id':3}
    command={**{key:dialog[key] for key in ('provider','lead_id','channel_id','conversation_id')},
             'action':'reply_draft','request_id':str(uuid4())}
    assert review.draft(member,command)=={'text':'Editable proposal'}
    assert model.call_args.args[1:6]==(provider,'source','chat',command['request_id'],[customer])
    model.reset_mock()
    dialog['can_send']=False
    with pytest.raises(TenantLinearError,match='ai_permission_required'):
        review.draft(member,command)
    model.assert_not_called()


def test_kommo_draft_resolves_one_talk_and_rejects_other_chat_before_model(monkeypatch):
    tenant=str(uuid4())
    profile={'tenant_id':tenant,'telegram_id':11}
    monkeypatch.setattr(review,'_require_kommo_deal',lambda *_:tenant)
    generator=Mock(return_value={'text':'Kommo draft'})
    monkeypatch.setattr('tenant_tiktok_ai_draft.generate_for_route',generator)
    channel='telegram'
    foreign=False

    async def request(current, method, path, params=None):
        assert current==tenant and method=='GET'
        if path=='talks':
            return {'_embedded':{'talks':[{'talk_id':17,'chat_id':'allowed','entity_id':31,
                                           'origin':channel,'entity_type':'lead'}]}}
        if path=='talks/17/messages':
            return {'_embedded':{'messages':[{'id':'message','chat_id':'foreign' if foreign else 'allowed',
                                              'origin':channel,'type':'incoming','text':'Synthetic',
                                              'created_at':1790000000}]}}
        assert path=='leads/31'
        return {'id':31}

    command={'action':'reply_draft','provider':'kommo','channel_id':channel,'conversation_id':'',
             'lead_id':31,'request_id':str(uuid4())}
    assert asyncio.run(review.kommo_draft(profile,command,request))=={'text':'Kommo draft'}
    assert generator.call_args.args[1:4]==('kommo',channel,'allowed')
    foreign=True
    with pytest.raises(TenantLinearError,match='ai_permission_required'):
        asyncio.run(review.kommo_draft(profile,command,request))
    generator.assert_called_once()
