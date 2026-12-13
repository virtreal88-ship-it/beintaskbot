import json

import pytest

from tenant_connect_review_text import customer_reply


@pytest.mark.parametrize(('output','expected'), [
    ('**Müştəriyə cavab:**\nSalam! Hansı mövzuda kömək lazımdır?\n\n**Əməkdaş üçün qeyd:**\nMüştəri məhsulu qeyd etməyib.',
     'Salam! Hansı mövzuda kömək lazımdır?'),
    ('### Ответ клиенту: Уточните, пожалуйста, модель.\n> **Заметка для сотрудника:** скрыть',
     'Уточните, пожалуйста, модель.'),
    ('Customer-facing reply\nPlease share your order number.\n## Internal note: do not disclose',
     'Please share your order number.'),
    ('## Əməkdaş üçün qeyd\nGizli məlumat', ''),
    ('Подскажите номер заказа.\n**Внутренняя заметка:** непублично', 'Подскажите номер заказа.'),
    ('Could you clarify what you mean by “staff note”?\nInternal notes are supported.',
     'Could you clarify what you mean by “staff note”?\nInternal notes are supported.'),
    ('**Təşəkkürlər!**\n[Menecer](/contact)', '**Təşəkkürlər!**\n[Menecer](/contact)'),
])
def test_public_reply_field_strips_only_section_labels(output,expected):
    assert customer_reply(output)==expected


def test_json_contract_never_exposes_a_separate_field_or_raw_prose():
    assert customer_reply(json.dumps({'reply':'Salam!\n\n**Əməkdaş üçün qeyd:** gizli'}),envelope=True)=='Salam!'
    assert customer_reply(json.dumps({'reply':'Salam!','staff_note':'gizli'}),envelope=True)==''
    assert customer_reply(json.dumps({'internal_note':'gizli'}),envelope=True)==''
    assert customer_reply('gizli',envelope=True)==''
    assert customer_reply('**Müştəriyə cavab:** Salam!\n**Əməkdaş üçün qeyd:** gizli',envelope=True)=='Salam!'
