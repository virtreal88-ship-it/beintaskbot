from contextlib import closing
from cryptography.fernet import Fernet
from account import Source
from direct_store import Inbox
from phone_evidence import candidates,evidence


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
    import pytest
    with pytest.raises(LookupError):evidence(source,'a')
