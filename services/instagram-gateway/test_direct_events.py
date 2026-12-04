import time
from contextlib import closing
from test_direct import direct,page
import direct_events


def test_prearrival_edit_deletion_and_stale_poll(direct):
    inbox=direct.inbox
    row=page()
    item=row['messages']['data'][0]
    stamp=int(time.time()*1000)
    def ingest(payload,offset=0,account='42',sender='7',recipient='42'):
        with closing(direct.provider.source.connect()) as db,db:
            direct_events.ingest(db,[{'id':account,'messaging':[{'sender':{'id':sender},'recipient':{'id':recipient},
                                'timestamp':stamp+offset,**payload}]}],{'42'})
    edit=lambda n,text:{'message_edit':{'mid':item['id'],'num_edit':n,'text':text}}
    ingest(edit(2,'corrected'))
    ingest(edit(1,'older'),10)
    ingest(edit(3,'wrong account'),20,account='888')
    ingest(edit(4,'wrong peer'),20,sender='77')
    inbox.save_page(None,[row],None,{'42'})
    m=inbox.history(row['id'],5)[0]
    assert m['body']=='corrected' and m['edited'] is True
    item['attachments']=[{'id':'image','mime_type':'image/png'}]
    for _ in range(2):ingest({'message':{'mid':item['id'],'is_deleted':True}})
    inbox.save_page(None,[row],None,{'42'})
    m=inbox.history(row['id'],5)[0]
    assert m['deleted'] is True and not m['body'] and not m.get('attachments')
    assert not inbox.dialogs(0,5)[0]['preview']


def test_seen_reaction_actor_and_out_of_order_removal(direct):
    row=page()
    row['messages']['data'].append({'id':'out','from':{'id':'42'},'created_time':row['updated_time'],'message':'out'})
    direct.inbox.save_page(None,[row],None,{'42'})
    stamp=int(time.time()*1000)
    def deliver(parts):
        with closing(direct.provider.source.connect()) as db,db:
            direct_events.ingest(db,[{'id':'42','messaging':[
                {'timestamp':stamp+n,'sender':{'id':'7'},'recipient':{'id':'42'},**payload} for n,payload in parts]}],{'42'})
    deliver([(0,{'read':{'mid':'m_01'}}),(0,{'read':{'mid':'out'}}),
             (1,{'reaction':{'action':'react','mid':'out','emoji':'👍'}})])
    by_id={m['id']:m for m in direct.inbox.history(row['id'],5)}
    assert 'seen_at' not in by_id['m_01'] and by_id['out']['seen_at']==stamp*1000
    assert by_id['out']['reactions']==[{'sender':'customer','emoji':'👍'}]
    deliver([(2,{'reaction':{'action':'unreact','mid':'out'}}),(1,{'reaction':{'action':'react','mid':'out','emoji':'👍'}})])
    assert 'reactions' not in next(m for m in direct.inbox.history(row['id'],5) if m['id']=='out')
