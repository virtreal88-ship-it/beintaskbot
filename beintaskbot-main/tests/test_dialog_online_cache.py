from tenant_dialog_cache import encode_page, permits_read_window


def test_only_the_exact_requested_route_receives_a_read_window():
    dialog = dict(provider='connect', lead_id=7, channel_id='channel-a', conversation_id='shared')
    query = dict(dialog, lead_id='7', compact_history='1')
    assert permits_read_window(query, {'dialog': dialog})
    for key in dialog:
        assert not permits_read_window(dict(query, **{key: 'other'}), {'dialog': dialog})
    for option in ('before', 'anchor', 'observed_operator_id', 'support_case_only', 'group_work_revision'):
        assert not permits_read_window(dict(query, **{option: '1'}), {'dialog': dialog})
    assert not permits_read_window(query, {'combined_dialog': dialog})
    assert not permits_read_window(dict(query, compact_history='0'), {'dialog': dialog})


def test_only_authorized_current_rows_can_be_restored():
    rows = [{'id': 'a', 'body': 'first'}, {'id': 'b', 'body': 'removed'},
            {'id': 'c', 'body': 'old'}]
    old = encode_page({'messages': rows}, 'messages', '')
    hashes = ','.join(old['cache_page']['hashes'])
    current = [{'body': 'new', 'id': 'c'}, {'body': 'first', 'id': 'a'}]
    delta = encode_page({'messages': current, 'can_send': False}, 'messages', hashes)
    assert delta['result'] == {'messages': [current[0], 0], 'can_send': False}
    assert old['result']['messages'] == rows
    known_context=delta['cache_page']['context']
    unchanged=encode_page({'messages':current,'can_send':False},'messages',hashes,known_context)
    assert unchanged['cache_page']['reuse_context'] and 'can_send' not in unchanged['result']
    updated=encode_page({'messages':current,'can_send':True},'messages',hashes,known_context)
    assert updated['result']['can_send'] and not updated['cache_page']['reuse_context']
    assert encode_page({'messages': []}, 'messages', hashes)['result']['messages'] == []
    for malformed in ('X' * 32, '1' * 3333, '0' * 32 + ','):
        assert encode_page({'messages': current}, 'messages', malformed)['result']['messages'] == current
