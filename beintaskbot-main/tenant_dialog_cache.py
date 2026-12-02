"""Encode the current authorized projection using records the browser already has."""
import hashlib
import json
import re


def encode_page(result, field, previous):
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
        digest = hashlib.sha256(json.dumps(row, sort_keys=True, separators=(',', ':'),
                                           ensure_ascii=False).encode()).hexdigest()[:32]
        hashes.append(digest)
        records.append(indices.get(digest, row))
    return {'success': True, 'result': {**result, field: records},
            'cache_page': {'field': field, 'hashes': hashes}}
