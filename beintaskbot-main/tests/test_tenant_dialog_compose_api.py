from tenant_dialog_compose_api import normalize_international_number, _find_exact_routes
from tenant_linear_policy import TenantLinearError


def test_new_chat_requires_explicit_international_number():
    assert normalize_international_number('+994501234567') == '994501234567'
    for value in ('994501234567', '0501234567', '+0123456789', '+12345', '+1234567890123456', None):
        try:
            normalize_international_number(value)
        except TenantLinearError:
            pass
        else:
            raise AssertionError(f'accepted invalid number: {value!r}')


def test_existing_chat_lookup_is_exact_and_scoped_to_selected_channel():
    class Cursor:
        query = ''
        params = None

        def execute(self, query, params):
            self.query, self.params = query, params

        def fetchall(self):
            return []

    cur = Cursor()
    _find_exact_routes(cur, 'tenant-a', 'channel-a', '994501234567')
    assert 'c.tenant_id=%s::uuid AND c.connect_channel_id=%s::uuid' in cur.query
    assert 'regexp_replace(COALESCE(c.phone' in cur.query
    assert 'c.conversation_id=ANY(%s::text[])' in cur.query
    assert 'i.tenant_id=c.tenant_id AND i.connect_channel_id=c.connect_channel_id' in cur.query
    assert 'LIKE' not in cur.query.upper() or 'NOT LIKE' in cur.query.upper()
    assert cur.params[0:3] == ('tenant-a', 'channel-a', '994501234567')
    assert cur.params[3] == ['994501234567@s.whatsapp.net', '994501234567@c.us']



def test_task_composer_requires_current_linked_contact_and_exact_number(monkeypatch):
    from unittest.mock import Mock
    from tenant_dialog_compose_api import _validate_task_phone
    profile={'tenant_id':'tenant-a','telegram_id':42}
    monkeypatch.setattr('tenant_native_task_links.task_for_read',
                        lambda cur,actor,task_id:(profile,{'contact_id':'contact-a'}))
    monkeypatch.setattr('tenant_crm_native_access.scoped_sql',lambda *args:('TRUE',[]))
    cursor=Mock()
    cursor.fetchone.return_value={'phone':'+994 (50) 123-45-67'}
    _validate_task_phone(cursor,profile,'task-a','994501234567')
    assert cursor.execute.call_args.args[1]==['tenant-a','task-a','contact-a']
    for actual,number in (({'phone':'+994501234567'},'994509999999'),(None,'994501234567')):
        cursor.fetchone.return_value=actual
        try:
            _validate_task_phone(cursor,profile,'task-a',number)
        except TenantLinearError as error:
            assert error.status==409
        else:
            raise AssertionError('Accepted a recipient not confirmed for the task')


def test_task_dialog_links_are_exact_and_survive_reopening(monkeypatch):
    from unittest.mock import MagicMock
    from tenant_dialog_compose_api import _link_task_dialog
    from tenant_native_task_links import task_dialogs
    profile={'tenant_id':'tenant-a','telegram_id':42}
    route={'channel_id':'channel-a','conversation_id':'123@s.whatsapp.net','lead_id':17}
    cursor=MagicMock()
    _link_task_dialog(cursor,'tenant-a',{'task_id':'task-a','phone':'994501234567'},'contact-a',route)
    sql,args=cursor.execute.call_args.args
    assert 'ON CONFLICT DO NOTHING' in sql
    assert args==('tenant-a','task-a','contact-a','994501234567','channel-a','123@s.whatsapp.net',17)
    connect=MagicMock()
    connect.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value=cursor
    monkeypatch.setattr('tenant_native_task_links._connect',connect)
    monkeypatch.setattr('tenant_native_task_links.task_for_read',lambda *a:(profile,{'contact_id':'contact-a'}))
    monkeypatch.setattr('tenant_crm_native_access.scoped_sql',lambda *a:('TRUE',[]))
    monkeypatch.setattr('tenant_connect_direct_identity.verified_phone_jid',lambda *a:'994501234567@s.whatsapp.net')
    monkeypatch.setattr('tenant_connect_identity.conflicted',lambda *a:False)
    allowed={'value':True}

    def authorize(*a):
        if not allowed['value']:
            raise TenantLinearError('revoked',403)
        return ('tenant-a',42,None,{})
    monkeypatch.setattr('tenant_native_task_context.authorized_route',authorize)
    cursor.fetchone.return_value={'phone':'+994 (50) 123-45-67'}
    cursor.fetchall.return_value=[{'connect_channel_id':'channel-a','conversation_id':route['conversation_id'],'lead_id':17}]
    for _ in range(2):
        assert task_dialogs(profile,'task-a')[0]['lead_id']==17
        assert cursor.execute.call_args.args[1]==('tenant-a','task-a','contact-a','994501234567')
    allowed['value']=False
    assert task_dialogs(profile,'task-a')==[]


def test_document_compose_validates_origin_and_never_mixes_targets(monkeypatch):
    import pytest
    from tenant_dialog_compose_api import _validate_payload
    monkeypatch.setattr('tenant_dialog_compose_api._expected',lambda *a:None)
    context='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
    base={'channel_id':context,'request_id':context,'phone':'+994501234567','text':'fixture'}
    native=_validate_payload({},dict(base,deal_source='native',deal_id=context))
    assert (native['deal_source'],native['deal_id'])==('native',context)
    imported=_validate_payload({},dict(base,task_source='kommo',task_id='72'))
    assert imported['task_ref']=='72' and 'deal_id' not in imported
    with pytest.raises(TenantLinearError):
        _validate_payload({},dict(base,deal_source='native',deal_id=context,task_source='kommo',task_id='72'))
    with pytest.raises(TenantLinearError):
        _validate_payload({},dict(base,deal_source='kommo_task',deal_id='72'))


def test_deal_compose_route_is_bound_to_exact_origin_and_read_access(monkeypatch):
    from unittest.mock import Mock
    from tenant_dialog_compose_api import _link_deal_dialog
    from tenant_deal_dialogs import composed_routes
    cur=Mock()
    policy=Mock(profile={'tenant_id':'tenant-a','role':'employee'})
    target=('contact-a','994501234567','account','generation')
    route={'channel_id':'channel-a','conversation_id':'peer','lead_id':61}
    _link_deal_dialog(cur,'tenant-a',{'deal_source':'kommo','deal_id':'17'},target,route)
    assert cur.execute.call_args.args[1]==('tenant-a','kommo','17','account','generation',
        'contact-a','994501234567','channel-a','peer',61)
    cur.fetchall.return_value=[dict(lead_id=61,connect_channel_id='channel-a',conversation_id='peer')]
    monkeypatch.setattr('tenant_connect_direct_identity.verified_phone_jid',lambda *a:'994501234567@s.whatsapp.net')
    monkeypatch.setattr('tenant_connect_identity.conflicted',lambda *a:False)
    proof=Mock()
    monkeypatch.setattr('tenant_deal_dialogs.assert_route',proof)
    assert composed_routes(cur,policy,'kommo','17',target)[0]['lead_id']==61
    assert cur.execute.call_args.args[1]==('tenant-a','kommo','17','account','generation','contact-a','994501234567')
    proof.side_effect=TenantLinearError('revoked',403)
    assert not composed_routes(cur,policy,'kommo','17',target)
