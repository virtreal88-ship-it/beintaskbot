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
    fake=Mock()
    from contextlib import nullcontext
    fake.cursor.return_value=nullcontext(Mock())
    monkeypatch.setattr('tenant_platform._connect',lambda:nullcontext(fake))
    monkeypatch.setattr(review,'_route_context',lambda *a,**kw:(member['tenant_id'],3,{},{}))
    monkeypatch.setattr('tenant_ai_reply_episode.display_route_close',lambda *a:None)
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


@pytest.mark.parametrize('state,operator,agent_state,reason,allowed',[
    ('waiting',None,'active','',False),
    ('accepted',4,'human','operator_accepted',False),
    ('accepted',3,'human','operator_accepted',True),
    ('accepted',3,'paused','operator_accepted',False),
    ('accepted',3,'human','manager_replied',False),
    ('closed',3,'human','operator_accepted',False),
])
def test_connect_semi_automatic_requires_exact_current_staff_acceptance(monkeypatch,state,operator,agent_state,reason,allowed):
    tenant,channel=str(uuid4()),str(uuid4())
    cur=Mock()
    cur.fetchone.return_value={'state':agent_state,'reason':reason}
    lock=Mock()
    monkeypatch.setattr('tenant_ai_dialog_scope.lock_dialog',lock)
    monkeypatch.setattr('tenant_dialog_lifecycle.enabled',lambda *a:True)
    monkeypatch.setattr('tenant_dialog_lifecycle._row',lambda *a:{
        'state':state,'operator_id':operator,'id':'accepted-episode','revision':7})
    route=('connect',channel,'customer',31)
    if allowed:
        assert review._review_acceptance(cur,tenant,3,route)==('accepted-episode',7)
        lock.assert_called_once_with(cur,tenant,'connect',channel,'customer')
    else:
        with pytest.raises(TenantLinearError):
            review._review_acceptance(cur,tenant,3,route)


def test_kommo_access_without_employee_acceptance_cannot_start_a_review_draft():
    command={'action':'reply_draft','provider':'kommo','channel_id':'telegram',
             'conversation_id':'','lead_id':31,'review':True}
    async def no_external_io(*args,**kwargs):
        raise AssertionError("No provider read before authorized acceptance")
    assert asyncio.run(review.kommo_draft({},command,no_external_io))=={'available':False}


@pytest.mark.parametrize('mode,acceptance,expected',[
    ('manual',True,False),('automatic',True,False),('review',False,False),('review',True,True),
])
def test_only_accepted_semi_automatic_mode_enters_draft_generator(monkeypatch,mode,acceptance,expected):
    from contextlib import nullcontext
    tenant=str(uuid4())
    conn=Mock()
    conn.cursor.side_effect=lambda:nullcontext(Mock())
    monkeypatch.setattr('tenant_platform._connect',lambda:nullcontext(conn))
    monkeypatch.setattr('tenant_operator_access.access',lambda *a:(tenant,3,None))
    monkeypatch.setattr(review,'_route_context',lambda *a,**k:(tenant,3,{}, {'mode':mode}))
    if not acceptance:
        def deny(*a):
            raise TenantLinearError('ai_dialog_assignment_required',409)
        monkeypatch.setattr(review,'_review_acceptance',deny)
    else:
        monkeypatch.setattr(review,'_review_acceptance',lambda *a:('accepted',1))
    route={'provider':'connect','channel_id':'source','conversation_id':'customer','lead_id':31}
    get_history=Mock(return_value={'dialog':{**route,'can_send':True},'messages':[]})
    evidence=Mock(return_value=([{'id':'new','body':'help','direction':'incoming'}],'episode-proof'))
    monkeypatch.setattr('tenant_ai_reply_episode.review_connect_messages',evidence)
    monkeypatch.setattr('tenant_dialog_lifecycle._transition_source',lambda *a,**k:(True,True))
    model=Mock(return_value={'text':'Staff may edit this draft.'})
    monkeypatch.setattr('tenant_operator_dialogs.history',get_history)
    monkeypatch.setattr('tenant_tiktok_ai_draft.generate_for_route',model)
    result=review.draft({'tenant_id':tenant,'telegram_id':3},{**route,'review':True})
    if expected:
        assert result=={'text':'Staff may edit this draft.'}
        model.assert_called_once()
        assert model.call_args.kwargs['review'] is True
        get_history.assert_not_called()
        current=model.call_args.args[6]
        assert current(Mock())[2]['draft_context_identity']=='episode-proof'
        evidence.return_value=([], 'new-proof')
        with pytest.raises(TenantLinearError,match='ai_tool_context_changed'):
            current(Mock())
    else:
        assert result=={'available':False}
        get_history.assert_not_called()
        model.assert_not_called()


@pytest.mark.parametrize('provider',['connect','operator_widget','kommo'])
@pytest.mark.parametrize('mode',['manual','review','automatic'])
def test_explicit_draft_is_mode_independent_and_ignores_schedule(monkeypatch,provider,mode):
    dialog={'provider':provider,'lead_id':31,'channel_id':'source','conversation_id':'chat','can_send':True}
    monkeypatch.setattr('tenant_operator_dialogs.history',lambda *a,**k:{'dialog':dialog,'messages':[{'body':'Synthetic','direction':'incoming'}]})
    def context(cur,profile,route,*,respect_schedule):
        assert respect_schedule is False
        assert route==(provider,'source','chat',31)
        return profile['tenant_id'],profile['telegram_id'],{}, {'id':'synthetic','mode':mode}
    monkeypatch.setattr(review,'_route_context',context)
    from contextlib import nullcontext
    fake=Mock(); fake.cursor.return_value=nullcontext(Mock())
    monkeypatch.setattr('tenant_platform._connect',lambda:nullcontext(fake))
    monkeypatch.setattr('tenant_ai_reply_episode.display_route_close',lambda *a:None)
    def generate(*args,**kwargs):
        assert kwargs['review'] is False
        assert args[6](None)[3]['mode']==mode
        return {'text':'Editable synthetic draft'}
    monkeypatch.setattr('tenant_tiktok_ai_draft.generate_for_route',generate)
    command={**dialog,'action':'reply_draft','request_id':str(uuid4())};command.pop('can_send')
    assert review.draft({'tenant_id':str(uuid4()),'telegram_id':3},command)['text']=='Editable synthetic draft'
