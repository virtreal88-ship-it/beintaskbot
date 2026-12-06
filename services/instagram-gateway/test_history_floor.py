import time
from contextlib import closing

import pytest

import direct_events
import direct_comments
from history_floor import cutoff, reset
from test_direct import direct, page


def test_reset_leaves_fresh_messages_and_blocks_reimport(direct):
    inbox = direct.inbox
    now = int(time.time())
    floor = (now - 5) * 1000000
    recent, empty = page(now - 10), page(now - 15)
    empty['id'] = 'older-thread'
    live = {**recent['messages']['data'][0], 'id':'new', 'created_time':now-1}
    recent['messages']['data'].append(live)
    inbox.save_page('graph_conversations', [recent, empty], 'next', {'42'})
    args = ('tenant','source','42')
    with closing(direct.provider.source.connect()) as db:
        direct_comments.install(db)
        db.execute("INSERT INTO ig_comments(owner,id,media) VALUES (?,?,?)",("42","9","7"))
        db.commit()
        with pytest.raises(ValueError, match='account_mismatch'):
            reset(db, ('tenant','wrong','42'), floor, apply=True)
        assert reset(db,args,floor) == {'messages':2,'dialogs':1}
        assert cutoff(db) == 0
        assert reset(db,args,floor,apply=True) == {'messages':2,'dialogs':1}
        assert reset(db,args,floor,apply=True) == {'messages':0,'dialogs':0}
        with pytest.raises(ValueError, match='boundary_already_set'):
            reset(db,args,floor+1,apply=True)
        assert db.execute("SELECT count(*) FROM incoming_receipts").fetchone()[0] == 3
        assert db.execute("SELECT count(*) FROM ig_comments").fetchone()[0] == 1
        assert cutoff(db) == floor

    inbox.save_page('graph_conversations',[recent,empty],None,{'42'})
    assert [row['id'] for row in inbox.dialogs(0,10)] == [recent['id']]
    assert [row['id'] for row in inbox.history(recent['id'],10)] == ['new']

    # Same thread can reappear after a genuine new event; no stale page or
    # delayed webhook can bring back the discarded message.
    with closing(direct.provider.source.connect()) as db, db:
        events = [
            {'timestamp':(now-9)*1000,'sender':{'id':'7'},'recipient':{'id':'42'},
             'message':{'mid':'m_01','text':'stale'}},
            {'timestamp':now*1000,'sender':{'id':'7'},'recipient':{'id':'42'},
             'message':{'mid':'return','text':'fresh'}},
        ]
        direct_events.ingest(db,[{'id':'42','messaging':events}],{'42'})
        assert [r[0] for r in db.execute('SELECT mid FROM direct_pending_messages')] == ['return']
    empty['updated_time']=now
    empty['messages']['data'].append({**live,'id':'return','created_time':now})
    inbox.save_page(None,[empty],None,{'42'})
    assert [row['id'] for row in inbox.history(empty['id'],10)] == ['return']
    assert direct.provider.status()['state'] == 'connected'
