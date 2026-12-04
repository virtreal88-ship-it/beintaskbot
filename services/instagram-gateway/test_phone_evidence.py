from contextlib import closing
from cryptography.fernet import Fernet
from account import Source
from direct_store import Inbox
from phone_evidence import candidates,evidence
import pytest


def test_extract_explicit_az_and_international_numbers():
    assert candidates('050 123 45 67')==['+994501234567']
    assert candidates('мой номер: 050 123 45 67')==['+994501234567']
    assert candidates('Telefon nömrəm +90 555 123 45 67')==['+905551234567']
    assert candidates('мой номер +994501234567 или 055 123 45 67')==['+994501234567','+994551234567']
    for body in ('Заказ 0501234567','Номер заказа 0501234567','Tracking number 0501234567',
                 'Купил телефон за 0501234567','https://shop.test/0501234567','2026-12-04','@0501234567','в 12:00'):
        assert not candidates(body)


def test_only_incoming_text_from_exact_peer_on_connected_account(tmp_path):
    source=Source(str(tmp_path/'inbox.sqlite'),Fernet.generate_key(),'t','s')
    Inbox(source)
    source.save('11','example',{'graph_token':'synthetic'})
    with closing(source.connect()) as db,db:
        for thread,peer in [('a','22'),('b','33')]:
            db.execute("INSERT INTO threads VALUES(?,?,?,?,?,0,0,0)",(thread,peer,peer,peer,None))
        db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?)',[
            ('a','x','22','incoming','text','мой номер 050 123 45 67',100),
            ('a','y','22','incoming','text','мой номер 050 123 45 67',101),
            ('a','z','11','outgoing','text','050 000 00 01',102),
            ('a','other','34','incoming','text','050 000 00 02',103),
            ('b','private','33','incoming','text','050 000 00 03',104)])
    assert evidence(source,'a')=={'account_id':'11','thread':'a','peer':'22','truncated':False,
                                   'phones':[{'phone':'+994501234567','message_id':'x'}]}
    source.disconnect()
    with pytest.raises(LookupError):evidence(source,'a')


@pytest.mark.parametrize('old_trigger',[False,True])
def test_first_poll_on_migrated_history_drains_existing_queue(tmp_path,monkeypatch,old_trigger):
    import direct_store
    from test_direct import page
    source=Source(str(tmp_path/'migrated.sqlite'),Fernet.generate_key(),'tenant','source')
    source.save('42','owner',{'graph_token':'synthetic'})
    row=page();thread=row['id']
    with monkeypatch.context() as setup:
        setup.setattr(direct_store,'install_phone_evidence',lambda db:None)
        setup.setattr(direct_store,'index_phone_evidence',lambda db,thread:None)
        history=Inbox(source);history.save_page(None,[row],None,{'42'})
    if old_trigger:
        with closing(source.connect()) as db,db:
            db.execute('CREATE TABLE phone_pending(thread TEXT,id TEXT,PRIMARY KEY(thread,id))')
            db.execute('INSERT INTO phone_pending SELECT thread,id FROM messages')
            db.execute("""CREATE TRIGGER phone_change AFTER UPDATE ON messages BEGIN
                INSERT OR IGNORE INTO phone_pending VALUES(NEW.thread,NEW.id); END""")
    inbox=Inbox(source)
    with closing(source.connect()) as db:
        assert db.execute('SELECT count(*) FROM phone_pending').fetchone()[0]==1
    row['messages']['data'][0]['message']='Мой номер: 050 123 45 67'
    inbox.save_page(None,[row],None,{'42'})
    assert evidence(source,thread)['phones']==[{'phone':'+994501234567','message_id':'m_01'}]
    with closing(source.connect()) as db,db:
        db.execute('INSERT INTO conflicting_threads VALUES(?)',(thread,))
    with pytest.raises(LookupError):evidence(source,thread)
