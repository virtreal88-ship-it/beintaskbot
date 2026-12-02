"""Encode the current authorized projection using records the browser already has."""
import hashlib
import json
import re


def permits_read_window(query, result):
    dialog = result.get('dialog') or {}
    return (query.get('compact_history') == '1'
            and not any(query.get(key) for key in ('before', 'anchor', 'observed_operator_id',
                                                   'support_case_only', 'group_work_revision'))
            and not result.get('combined_dialog')
            and all(query.get(key) and str(dialog.get(key)) == str(query[key])
                    for key in ('provider', 'lead_id', 'channel_id', 'conversation_id')))


def fingerprint(value):
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()[:32]


def encode_page(result, field, previous, previous_context=''):
    rows = result.get(field)
    if not isinstance(rows, list) or len(rows) > 100:
        return {'success': True, 'result': result}
    known = previous.split(',') if previous and len(previous) <= 3300 else []
    if len(known) > 100 or any(not re.fullmatch(r'[0-9a-f]{32}', value) for value in known):
        known = []
    indices = {value: index for index, value in enumerate(known)}
    hashes = []
    records = []
    for row in rows:
        digest = fingerprint(row)
        hashes.append(digest)
        records.append(indices.get(digest, row))
    context = {k: v for k, v in result.items() if k != field}
    context_hash = fingerprint(context)
    reuse_context = previous_context == context_hash
    return {'success': True, 'result': {**({} if reuse_context else context), field: records},
            'cache_page': {'field': field, 'hashes': hashes, 'context': context_hash,
                           'reuse_context': reuse_context}}
