import time
import uuid
from contextlib import closing
from datetime import datetime,timezone
import pytest

from direct_comments import command,ingest_changes,install,listing,mark_read,private_route,reconcile,replies,sync
from test_direct import direct,page


@pytest.fixture
def lead(direct):
    source=direct.provider.source
    with closing(source.connect()) as db,db:
        install(db)
        change={'field':'comments','value':{'id':'120','from':{'id':'7','username':'client'},
            'media':{'id':'301','media_product_type':'REELS','permalink':'https://www.instagram.com/reel/example/'},
            'timestamp':datetime.now(timezone.utc).isoformat(),'text':'Is this available?'}}
        ingest_changes(db,'42',[change,change,{'field':'messages','value':change['value']}])
    direct.inbox.save_page(None,[page()],None,{'42'})
    generation=direct.inbox.page_identity()['generation']
    return direct,{'id':'120','request':str(uuid.uuid4()),'generation':generation}


def test_public_reply_uses_exact_comment_and_safe_replay(lead):
    direct,base=lead
    rows=listing(direct)['items']
    assert len(rows)==1 and rows[0]['thread']==page()['id']
    assert rows[0]['permalink']=='https://www.instagram.com/reel/example/'
    args={**base,'action':'public_reply','text':'Reply'}
    graph=direct.provider.client.return_value
    graph.request.return_value={'id':'552'}
    assert command(direct,'10',args)==command(direct,'10',args)=={'state':'accepted','receipt':'552'}
    graph.request.assert_called_once_with('/v27.0/120/replies',payload={'message':'Reply'})
    assert [r['parent'] for r in listing(direct)['items']].count('120')==1
    with pytest.raises(ValueError):command(direct,'11',args)


def test_private_reply_one_per_comment_outcome_and_limits(lead):
    direct,base=lead
    graph=direct.provider.client.return_value
    args={**base,'action':'private_reply','text':'Details?','proof':private_route(direct,base['id'])}
    graph.request.side_effect=TimeoutError()
    assert command(direct,'10',args)['state']=='unknown'
    assert command(direct,'10',args)['state']=='unknown'
    assert command(direct,'11',{**args,'request':str(uuid.uuid4())})['state']=='already_pending_or_sent'
    graph.request.assert_called_once_with('/v27.0/me/messages',payload={'recipient':{'comment_id':'120'},'message':{'text':'Details?'}})
    source=direct.provider.source
    with closing(source.connect()) as db,db:
        db.execute("DELETE FROM ig_comment_ops")
        db.execute('UPDATE ig_comments SET created=?',(int(time.time())-7*86400,))
    assert command(direct,'10',args)['state']=='private_reply_unavailable'
    with closing(source.connect()) as db,db:
        db.execute('UPDATE ig_comments SET created=?',(int(time.time()),))
        db.execute("UPDATE ig_comment_media SET kind='LIVE'")
    assert command(direct,'10',args)['state']=='private_reply_unavailable'
    assert graph.request.call_count==2
    assert graph.request.call_args.args[0]=='/v27.0/me/live_media'


def test_moderation_receipts_and_route_guard(lead):
    direct,base=lead
    graph=direct.provider.client.return_value
    graph.request.return_value={'success':True}
    with pytest.raises(LookupError):command(direct,'10',{**base,'generation':'a'*32,'action':'delete'})
    with pytest.raises(LookupError):command(direct,'10',{**base,'id':'555','action':'delete'})
    graph.request.assert_not_called()
    for action in ('hide','unhide','delete'):
        args={**base,'request':str(uuid.uuid4()),'action':action}
        assert command(direct,'10',args)['state']=='accepted'
        if action!='delete':assert bool(listing(direct)['items'][0]['hidden'])==(action=='hide')
    assert not listing(direct)['items']
    assert graph.request.call_args_list[-1].args==('/v27.0/120',)
    assert graph.request.call_args_list[-1].kwargs=={'method':'DELETE'}


def test_comment_unread_is_actor_specific_and_new_arrivals_survive_old_read(lead):
    direct,base=lead
    first=listing(direct,actor='10')['summary']
    assert first['unread']==1
    args={'action':'mark_read','generation':base['generation'],'through':first['head']}
    with closing(direct.provider.source.connect()) as db,db:
        ingest_changes(db,'42',[{'field':'comments','value':{'id':'402','media':{'id':'301'},'text':'Second'}}])
    assert mark_read(direct,'10',args)['summary']['unread']==1
    assert mark_read(direct,'10',args)['summary']['unread']==1
    assert listing(direct,actor='11')['summary']['unread']==2


def test_verified_alias_event_indexes_to_pinned_owner_and_conflict_cannot_leak(lead):
    import direct_events
    direct,_=lead
    with closing(direct.provider.source.connect()) as db,db:
        entry={'id':'142','changes':[{'field':'comments','value':{'id':'611','media':{'id':'301'},'from':{'id':'7'},'text':'Lead'}}]}
        direct_events.ingest(db,[entry,{**entry,'id':'555'}],{'42','142'},on_comments=ingest_changes,canonical_owner='42')
        assert db.execute("SELECT count(*) FROM ig_comments WHERE owner='42' AND id='611'").fetchone()[0]==1
        assert not db.execute("SELECT 1 FROM ig_comments WHERE owner='142'").fetchone()
        db.execute("INSERT INTO conflicting_threads SELECT id FROM threads WHERE peer='7'")
    assert listing(direct)['items'][0]['thread'] is None
    with pytest.raises(LookupError):private_route(direct,'611')


def test_private_reply_requires_live_broadcast_and_confirmed_recipient(lead):
    direct,base=lead
    with closing(direct.provider.source.connect()) as db,db:
        db.execute("UPDATE ig_comment_media SET kind='LIVE'")
    graph=direct.provider.client.return_value
    graph.request.side_effect=[{'data':[{'id':'301'}]},{'message_id':'mid','recipient_id':'7'}]
    result=command(direct,'10',{**base,'action':'private_reply','text':'Reply','proof':private_route(direct,base['id'])})
    assert result=={'state':'accepted','receipt':'mid'}
    assert graph.request.call_args_list[1].kwargs['payload']['recipient']=={'comment_id':'120'}


def test_unknown_public_reply_is_reconciled_without_resending(lead):
    direct,base=lead;graph=direct.provider.client.return_value
    graph.request.side_effect=[TimeoutError(),{'data':[{'id':'991','from':{'id':'42'},
        'text':'Reply','timestamp':datetime.now(timezone.utc).isoformat()}]}]
    assert command(direct,'10',{**base,'action':'public_reply','text':'Reply'})['state']=='unknown'
    assert listing(direct,actor='10')['items'][0]['pending_checks']=={'public_reply':base['request']}
    assert 'pending_checks' not in listing(direct,actor='11')['items'][0]
    check={**base,'action':'reconcile','target_action':'public_reply'}
    with pytest.raises(LookupError):reconcile(direct,'11',check)
    assert reconcile(direct,'10',check)=={'state':'unknown','matching_messages':1}
    assert len([c for c in graph.request.call_args_list if 'payload' in c.kwargs])==1


def test_official_poll_and_replies_bound_to_owned_media(lead):
    direct,_=lead
    graph=direct.provider.client.return_value
    graph.request.side_effect=[
        {'data':[{'id':'301','media_product_type':'REELS','permalink':'https://www.instagram.com/reel/example/'}]},
        {'data':[{'id':'133','from':{'id':'93'},'timestamp':'2026-12-01T12:00:00+00:00','text':'New'}]},
        {'data':[{'id':'134','parent_id':'133','text':'Thread reply'},{'id':'135','parent_id':'400','text':'Other thread'}]},
    ]
    sync(direct);sync(direct)
    assert len(listing(direct)['items'])==2
    with pytest.raises(LookupError):replies(direct,'555',None)
    assert [(r['id'],r['parent']) for r in replies(direct,'133',None)['items']]==[('134','133')]
    assert graph.request.call_count==3


def test_ai_candidate_is_private_exact_incoming_and_never_sends(lead):
    from direct_comments import ai_candidate

    direct,base=lead
    graph=direct.provider.client.return_value
    row=ai_candidate(direct,'301','120')
    assert row['generation']!=base['generation'] and row['comment']=='120' and row['arrival']>0
    assert row['body']=='Is this available?' and not row['pending_or_done']
    assert 'peer' not in row and 'thread' not in row
    with pytest.raises(LookupError):
        ai_candidate(direct,'302','120')
    with closing(direct.provider.source.connect()) as db,db:
        db.execute("UPDATE ig_comments SET hidden=1 WHERE id='120'")
    with pytest.raises(LookupError):
        ai_candidate(direct,'301','120')
    with closing(direct.provider.source.connect()) as db,db:
        db.execute("UPDATE ig_comments SET hidden=0,peer='42' WHERE id='120'")
    with pytest.raises(LookupError):
        ai_candidate(direct,'301','120')
    with closing(direct.provider.source.connect()) as db,db:
        db.execute("UPDATE ig_comments SET peer='7' WHERE id='120'")
        db.execute("INSERT INTO ig_comment_ops(owner,request,actor,comment,action,digest,state,receipt,created) VALUES('42','op','10','120','public_reply','x','unknown',NULL,?)",(time.time(),))
    assert ai_candidate(direct,'301','120')['pending_or_done']
    graph.request.assert_not_called()


def test_comment_generation_capabilities_require_positive_current_reply(lead):
    from direct_comments import ai_capability
    direct,base=lead
    graph=direct.provider.client.return_value
    assert not ai_capability(direct)['comments_read']
    with closing(direct.provider.source.connect()) as db,db:
        db.execute("INSERT INTO ig_comment_sync(owner,status) VALUES('42','ok')")
        db.execute("""INSERT INTO ig_comment_ops(owner,request,actor,comment,action,digest,state,receipt,created,ai_generation)
          VALUES('42','historic','10','120','public_reply','d','accepted','555',?,'old')""",(int(time.time()),))
    epoch=ai_capability(direct)['generation']
    assert ai_capability(direct)=={'provider':'instagram','generation':epoch,'connected':True,
                                   'comments_read':True,'comments_reply':False,'schema':1}
    graph.request.return_value={'id':'556'}
    assert command(direct,'10',{**base,'action':'public_reply','text':'Synthetic reply'})['state']=='accepted'
    assert ai_capability(direct)['comments_reply']
    graph.request.assert_called_once()


def automatic_args(direct,base):
    import hashlib,json
    from direct_comments import ai_candidate
    c=ai_candidate(direct,'301',base['id'])
    revision=hashlib.sha256(json.dumps(['instagram',c['generation'],'301',base['id'],
        c['posted'],c['arrival'],c['body']],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
    return {**base,'generation':c['generation'],'action':'public_reply','text':'AI reply','publication':'301','revision':revision}


def test_ai_publication_requires_exact_lease_and_reserves_against_humans(lead):
    from direct_comments import ai_public_reply
    direct,base=lead;graph=direct.provider.client.return_value
    args=automatic_args(direct,base)
    graph.request.side_effect=[{'data':[]},{'id':'555'}]
    checks=[]
    def permit(exact):
        checks.append(exact)
        human={**base,'action':'public_reply','request':str(uuid.uuid4()),'text':'Different reply'}
        assert command(direct,'19',human)['state']=='already_pending_or_sent'
        return True
    assert ai_public_reply(direct,'10',args,authorize=permit)=={'state':'accepted','receipt':'555'}
    assert ai_public_reply(direct,'10',args,authorize=permit)=={'state':'accepted','receipt':'555'}
    assert checks==[args]
    assert graph.request.call_count==2
    assert graph.request.call_args.kwargs['payload']=={'message':'AI reply'}
    human={**base,'action':'public_reply','request':str(uuid.uuid4()),'text':'Different reply'}
    assert command(direct,'19',human)['state']=='already_pending_or_sent'


@pytest.mark.parametrize('fail',['human','human_unknown','lease','revision','native_reply','partial'])
def test_ai_publication_stops_before_sending(lead,fail):
    from direct_comments import ai_public_reply
    direct,base=lead;graph=direct.provider.client.return_value
    args=automatic_args(direct,base)
    if fail in ('human','human_unknown'):
        if fail=='human_unknown':graph.request.side_effect=TimeoutError()
        else:graph.request.return_value={'id':'888'}
        assert command(direct,'19',{**base,'action':'public_reply','text':'Other'})['state'] in ('accepted','unknown')
        graph.request.reset_mock(side_effect=True)
        args['request']=str(uuid.uuid4())
        assert ai_public_reply(direct,'10',args,authorize=lambda _:True)['state']=='already_pending_or_sent'
        graph.request.assert_not_called()
        return
    graph.request.return_value={
        'native_reply':{'data':[{'id':'801','from':{'id':'42'}}]},
        'partial':{'data':[],'paging':{'next':'https://example.invalid/elsewhere'}},
    }.get(fail,{'data':[]})
    if fail=='revision':args['revision']='f'*64
    assert ai_public_reply(direct,'10',args,authorize=lambda _:fail!='lease')['state']=='cancelled'
    assert graph.request.call_count==1
    assert 'payload' not in graph.request.call_args.kwargs


def test_private_feed_only_new_signed_refs_in_current_generation(lead,monkeypatch):
    from direct_comments import ai_feed,ai_identity,save
    direct,base=lead
    now=int(time.time())
    with closing(direct.provider.source.connect()) as db:
        identity=ai_identity(db,direct)
    def item(key,posted,peer='8'):
        return {'id':key,'media':{'id':'301'},'from':{'id':peer},
                'text':'Private for classifier','timestamp':datetime.fromtimestamp(posted,timezone.utc).isoformat()}
    def event(row):
        return {'field':'comments','value':row}
    with closing(direct.provider.source.connect()) as db,db:
        save(db,'42','301',item('400',now-5))
        batch=[event(item('400',now-5)),event(item('401',now-3700)),event(item('402',now-30)),
               event(item('403',now-20,'142')),event(item('404',now-2))]
        ingest_changes(db,'42',batch,signed_identity=identity,scoped_owner='142')
        ingest_changes(db,'42',batch,signed_identity=identity,scoped_owner='142')
        ingest_changes(db,'42',[event(item('405',now-1))])
    result=ai_feed(direct,identity['generation'],0,now-10)
    assert result['events']==[{'seq':result['through'],'publication':'301','comment':'404','posted':now-2}]
    assert ai_feed(direct,identity['generation'],result['through'],now-10)['events']==[]
    assert not result['more']
    with pytest.raises(LookupError):
        ai_feed(direct,'a'*32,0,now-10)
    direct.provider.client.return_value.request.assert_not_called()


def test_reconnect_same_instagram_account_invalidates_only_comment_ai_epoch(lead):
    from direct_comments import ai_capability,ai_candidate,ai_feed,ai_public_reply
    direct,base=lead
    old=ai_candidate(direct,'301','120')['generation']
    args=automatic_args(direct,base)
    direct.provider.source.save('42','owner',{'graph_token':'refreshed','refreshed_at':int(time.time())})
    assert ai_candidate(direct,'301','120')['generation']==old
    direct.provider.source.disconnect()
    direct.provider.source.save('42','owner',{'graph_token':'reconnected','refreshed_at':int(time.time())})
    new=ai_capability(direct)
    assert new['generation']!=old and not new['comments_reply']
    assert direct.inbox.page_identity()['generation']==base['generation']
    assert ai_feed(direct,new['generation'],0,int(time.time())-100)['events']==[]
    with pytest.raises(LookupError):
        ai_feed(direct,old,0,int(time.time())-100)
    with pytest.raises(LookupError):
        ai_public_reply(direct,'10',args,authorize=lambda _:True)
    direct.provider.client.return_value.request.assert_not_called()
