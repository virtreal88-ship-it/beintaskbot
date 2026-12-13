"""Customer-text boundary for operator-reviewed WhatsApp Connect drafts."""
import json
import re

REVIEW_CONTRACT = 'connect-review-customer-reply-v1'
REVIEW_INSTRUCTIONS = (
    '\n\nFor this WhatsApp Connect review, the reply field is copied into the message composer. '
    'It must contain only the words addressed to the customer, with no preface, role/section '
    'heading, commentary, analysis, handoff explanation or note to staff, even if other agent '
    'instructions ask for one. Do not put an internal note in any field of your response.'
)
REPLY_ONLY_INSTRUCTIONS = '\nReturn only a JSON object with a single string field named reply.'

# Match standalone labels (or a label followed by a colon), not ordinary uses
# such as "Internal notes are supported" or prose mentioning a staff note.
_DECORATION = r'[\s*_~`]*'
_START = r'^\s*(?:(?:#{1,6}|>|[-+])\s+)?' + _DECORATION
_END = _DECORATION + r'(?:[：:]' + _DECORATION + r'|$)'
_PUBLIC = re.compile(
    _START + r'(?:müştəriyə\s+cavab|müştəri\s+üçün\s+cavab|'
    r'ответ\s+(?:клиенту|для\s+клиента)|'
    r'(?:customer(?:[- ]facing)?\s+(?:response|reply)|(?:response|reply)\s+(?:to|for)\s+(?:the\s+)?customer))'
    + _END, re.I)
_PRIVATE = re.compile(
    _START + r'(?:əməkdaş(?:lar)?\s+üçün\s+qeyd|operator\s+üçün\s+qeyd|daxili\s+qeyd|'
    r'(?:заметка|примечание|комментарий)\s+(?:для\s+)?(?:сотрудника|оператора|команды)|'
    r'внутренн(?:яя\s+заметка|ее\s+примечание|ий\s+комментарий)|'
    r'(?:(?:internal|staff|operator|agent)\s+notes?|notes?\s+for\s+(?:the\s+)?(?:staff|operator|team)))'
    + _END, re.I)


def customer_reply(value, *, envelope=False):
    """Accept parsed public reply only; never pass a model envelope through."""
    if not isinstance(value, str):
        return ''
    text = value.strip()
    if envelope:
        try:
            payload = json.loads(text)
        except ValueError:
            # Compatibility with an explicit legacy customer/staff layout.
            # Do not guess where a customer message starts in unlabeled prose.
            if not _PUBLIC.match(text.splitlines()[0] if text else ''):
                return ''
        else:
            if not isinstance(payload, dict) or set(payload) != {'reply'}:
                return ''
            return customer_reply(payload['reply'])
    if not text or text.startswith(('{', '```')):
        return ''
    public = []
    for index, line in enumerate(text.splitlines()):
        if _PRIVATE.match(line):
            break
        if index == 0 and (heading := _PUBLIC.match(line)):
            line = line[heading.end():]
        public.append(line)
    return '\n'.join(public).strip()
