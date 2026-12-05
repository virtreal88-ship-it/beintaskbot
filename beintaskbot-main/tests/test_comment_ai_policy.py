import pytest

from tenant_comment_ai_policy import decision, observation
from tenant_linear_policy import TenantLinearError


GEN='a'*32
ROW={'provider':'instagram','generation':GEN,'publication':'23','comment':'44',
     'body':'Is it available?','posted':1000,'arrival':22,'pending_or_done':False}


def comment(**overrides):
    return observation('instagram',GEN,'23','44',ROW|overrides)


@pytest.mark.parametrize('wrong',[{'generation':'b'*32},{'publication':'99'},{'comment':'43'},
    {'provider':'tiktok'},{'posted':True},{'arrival':False},{'pending_or_done':1},{'body':' '}])
def test_private_target_does_not_accept_other_routes_or_malformed_proof(wrong):
    with pytest.raises(TenantLinearError):
        comment(**wrong)


def test_modes_cannot_leak_to_each_other():
    base={'selected':True,'authorized':True,'staff_id':7,'activated_at':900,'now':1001}
    for mode in ('manual','review','automatic'):
        for trigger in ('incoming','accepted','button'):
            accepted=7 if trigger=='accepted' else None
            expected={('manual','button'):'draft',('review','accepted'):'draft',
                      ('automatic','incoming'):'generate'}.get((mode,trigger),'blocked')
            assert decision(comment(),**base,mode=mode,trigger=trigger,accepted_by=accepted)==expected
    assert decision(comment(),**base,mode='automatic',trigger='incoming',generated=True)=='send'
    assert decision(comment(),**base,mode='review',trigger='accepted',accepted_by=8,generated=True)=='blocked'


def test_no_public_auto_for_direct_optin_history_stale_or_owned_work():
    base={'selected':True,'authorized':True,'mode':'automatic','trigger':'incoming',
          'activated_at':999,'now':1001,'generated':True}
    for unsafe in ({'selected':False},{'authorized':False},{'accepted_by':7},{'scheduled':False},
                   {'activated_at':1001},{'now':6000}):
        assert decision(comment(),**(base|unsafe))=='blocked'
    assert decision(comment(arrival=None),**base)=='blocked'
    assert decision(comment(pending_or_done=True),**base)=='blocked'
    assert comment().revision!=comment(body='Changed').revision


def test_private_worker_rechecks_exact_source_and_gateway_reply(monkeypatch):
    import asyncio
    from tenant_comment_ai_source import read
    import tenant_comment_ai_source as source
    import tenant_instagram_api,tenant_instagram_source
    monkeypatch.setattr(tenant_instagram_source,'source_for',lambda tenant:'current-source')
    monkeypatch.setattr(tenant_instagram_source,'allowed',lambda p,action:action=='update' and p['telegram_id']==7)
    monkeypatch.setattr(tenant_instagram_api,'target',lambda p,res:('private',{'pin':res}))
    calls=[]
    answer=ROW.copy()
    async def get(url,headers,params):
        calls.append((url,headers,params))
        return answer.copy()
    monkeypatch.setattr(source,'_get',get)
    profile={'tenant_id':'current-company','telegram_id':7}
    def run(profile=profile,source='current-source'):
        return asyncio.run(read(profile,'instagram',source,GEN,'23','44'))
    with pytest.raises(TenantLinearError):
        run(source='previous-source')
    with pytest.raises(TenantLinearError):
        run(profile|{'telegram_id':8})
    assert not calls
    assert run()==comment()
    assert calls==[('private',{'pin':'comments'},{'publication':'23','ai_candidate':'44'})]
    answer['generation']='b'*32
    with pytest.raises(TenantLinearError,match='comment_route_changed'):
        run()


def test_sources_are_opt_in_not_direct_or_all_and_use_real_capabilities():
    from tenant_comment_ai_policy import catalog,scope_for
    from tenant_ai_agents_policy import agent
    from tenant_ai_agents_store import _scopes_overlap
    connected=[{'id':'wa','provider':'connect','name':'WhatsApp'},
               {'id':'ig','provider':'instagram','name':'Instagram'},
               {'id':'tt','provider':'tiktok','name':'TikTok'}]
    caps={'connected':True,'comments_read':True,'comments_reply':True,'comment_agent_ready':True}
    proof=[{'provider':'instagram','source_id':'ig',**caps},
           {'provider':'connect','source_id':'wa',**caps},
           {'provider':'tiktok','source_id':'tt',**caps,'comments_reply':False}]
    assert catalog(connected,proof)==[{'id':'ig','provider':'instagram_comments','name':'Instagram'}]
    assert not catalog(connected,[{'provider':'instagram','source_id':'old',**caps}])
    direct=[{'provider':'instagram','channel_id':'ig'},{'provider':'all_channels'}]
    assert scope_for(direct,'instagram','ig') is None
    explicit=agent({'scopes':[{'provider':'instagram_comments','channel_id':'ig'}]})['scopes']
    assert scope_for(explicit,'instagram','ig')==explicit[0]
    assert scope_for(explicit,'instagram','old') is None
    assert not _scopes_overlap(explicit,direct)
    assert _scopes_overlap(explicit,explicit)
    with pytest.raises(TenantLinearError):
        agent({'scopes':[{'provider':'instagram_comments','channel_id':'ig','allow_group_messages':True}]})


def test_draft_delegates_one_public_comment_without_direct_or_crm_side_effects(monkeypatch):
    from tenant_comment_ai_source import generate_draft
    import tenant_tiktok_ai_draft
    calls=[]
    def draft(*args,**kwargs):
        calls.append((args,kwargs))
        return {'text':'Public draft'}
    monkeypatch.setattr(tenant_tiktok_ai_draft,'generate_for_route',draft)
    route=comment(body='Call +994502072240')
    result=generate_draft({'tenant_id':'company'},'source',route,'req',lambda row:None,lambda:None)
    assert result=={'text':'Public draft'}
    args,kwargs=calls[0]
    assert args[1:4]==('instagram','source','public-comment:'+route.revision)
    assert len(args[5])==1 and '502072240' not in args[5][0]['body']
    assert 'tool_route' not in kwargs and kwargs['public_comment'] is True


def test_capability_does_not_infer_reply_from_connectivity(monkeypatch):
    import asyncio
    import tenant_comment_ai_source as source
    import tenant_instagram_api,tenant_instagram_source
    monkeypatch.setattr(tenant_instagram_source,'source_for',lambda tenant:'current-source')
    monkeypatch.setattr(tenant_instagram_source,'allowed',lambda p,action:True)
    monkeypatch.setattr(tenant_instagram_api,'target',lambda p,res:('private',{'pin':res}))
    data={'provider':'instagram','generation':GEN,'connected':True,'comments_read':True,'comments_reply':False,'schema':1}
    async def exchange(url,headers,params):
        assert (url,headers,params)==('private',{'pin':'comments'},{'ai_capability':'1'})
        return dict(data)
    monkeypatch.setattr(source,'_get',exchange)
    profile={'tenant_id':'current-company','telegram_id':7}
    assert not asyncio.run(source.capability(profile,'instagram','current-source'))['comments_reply']
    with pytest.raises(TenantLinearError):
        asyncio.run(source.capability(profile,'instagram','other-source'))
    data['comments_reply']='true'
    with pytest.raises(TenantLinearError):
        asyncio.run(source.capability(profile,'instagram','current-source'))


def test_comment_opt_in_uses_sealed_current_capability_not_browser_or_direct(monkeypatch):
    import asyncio
    import tenant_comment_ai_source as source
    import tenant_comment_ai_selection as selection
    profile={'tenant_id':'company','telegram_id':7,'role':'owner','active':True}
    underlying=[{'provider':'instagram','id':'current','name':'Instagram'},
                {'provider':'connect','id':'wa','name':'WhatsApp'}]
    async def verified(*args):
        return {'provider':'instagram','generation':GEN,'connected':True,'comments_read':True,
                'comments_reply':True,'schema':1,'source_id':'current'}
    monkeypatch.setattr(source,'capability',verified)
    monkeypatch.setattr(selection,'time',lambda:100)
    proof=asyncio.run(selection.verify(profile,underlying))
    virtual={'provider':'instagram_comments','channel_id':'current'}
    assert selection.options(profile,underlying,proof,ready=True,now=102)==[
        {'id':'current','provider':'instagram_comments','name':'Instagram'}]
    assert selection.options(profile,underlying,proof,ready=False,now=102)==[]
    assert selection.options(profile,underlying,proof,ready=True,now=131)==[]
    pinned=selection.pin(profile,virtual,proof,ready=True,now=102)
    assert pinned['comment_generation']==GEN and pinned['comment_activated_at']==102
    assert selection.pin(profile,virtual,proof,ready=True,previous=pinned,now=119)==pinned
    assert selection.pin(profile,virtual,proof,ready=True,previous=pinned,reactivated=True,now=119)['comment_activated_at']==119
    with pytest.raises(TenantLinearError):
        selection.pin(profile,virtual,{'seal':True},ready=True,now=102)
    with pytest.raises(TenantLinearError):
        selection.pin({**profile,'telegram_id':8},virtual,proof,ready=True,now=102)
    with pytest.raises(TenantLinearError):
        selection.pin(profile,{**virtual,'provider':'instagram'},proof,ready=True,now=102)


def test_event_batch_rejects_old_content_leak_and_invalid_cursors():
    from tenant_comment_ai_source import event_page
    from tenant_linear_policy import TenantLinearError
    row={'seq':2,'publication':'56','comment':'92','posted':120}
    batch={'provider':'tiktok','generation':'a'*32,'events':[row],'through':2,'more':False}
    args=('tiktok','a'*32,1,115,130)
    assert event_page(*args,batch)==batch
    for change in ({'seq':1},{'posted':114},{'posted':142},{'body':'private'},{'comment':'x'}):
        with pytest.raises(TenantLinearError):
            event_page(*args,{**batch,'events':[{**row,**change}]})
    with pytest.raises(TenantLinearError):
        event_page(*args,{**batch,'events':[row,{**row,'seq':3}],'through':3})
    with pytest.raises(TenantLinearError):
        event_page(*args,{**batch,'through':3})
