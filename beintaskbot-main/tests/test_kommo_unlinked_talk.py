import asyncio
from unittest.mock import AsyncMock

import pytest

from tenant_chat_reader import read_unlinked_talk
from tenant_linear_policy import TenantLinearError


TALK = {'talk_id': 11, 'chat_id': 'synthetic-chat', 'origin': 'tiktok',
        'entity_id': None, 'entity_type': None, 'contact_id': None}
MESSAGE = {'id': 'm1', 'chat_id': 'synthetic-chat', 'origin': 'tiktok', 'type': 'incoming'}


def test_talk_context_uses_no_deal_and_checks_permissions_twice():
    request = AsyncMock(side_effect=[TALK, {'_embedded': {'messages': [MESSAGE]}}])
    authorize = AsyncMock(return_value=True)
    assert asyncio.run(read_unlinked_talk('tenant', 11, 'synthetic-chat', 'TikTok',
                                           request, authorize)) == (TALK, [MESSAGE])
    assert [call.args for call in request.call_args_list] == [
        ('tenant', 'GET', 'talks/11'), ('tenant', 'GET', 'talks/11/messages')]
    assert [call.args for call in authorize.call_args_list] == [('tenant', TALK), ('tenant', TALK)]


@pytest.mark.parametrize('change', [{'entity_id': 42}, {'talk_id': 12}, {'chat_id': 'other'}, {'origin': 'telegram'}])
def test_talk_from_another_route_or_linked_to_a_deal_fails_before_history(change):
    request = AsyncMock(return_value={**TALK, **change})
    authorize = AsyncMock(return_value=True)
    with pytest.raises(TenantLinearError):
        asyncio.run(read_unlinked_talk('tenant', 11, 'synthetic-chat', 'tiktok', request, authorize))
    request.assert_awaited_once()
    authorize.assert_not_called()


@pytest.mark.parametrize('rights,calls', [([False], 1), ([True, False], 2)])
def test_absent_or_revoked_dialog_rights_do_not_return_history(rights, calls):
    request = AsyncMock(side_effect=[TALK, {'messages': [MESSAGE]}])
    authorize = AsyncMock(side_effect=rights)
    with pytest.raises(TenantLinearError) as error:
        asyncio.run(read_unlinked_talk('tenant', 11, 'synthetic-chat', 'tiktok', request, authorize))
    assert error.value.status == 403
    assert request.await_count == calls


def test_history_never_returns_messages_from_another_chat():
    request = AsyncMock(side_effect=[TALK, {'messages': [{**MESSAGE,'chat_id':'other'}]}])
    with pytest.raises(TenantLinearError):
        asyncio.run(read_unlinked_talk('tenant', 11, 'synthetic-chat', 'tiktok',
                                       request, AsyncMock(return_value=True)))
