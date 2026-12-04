"""Semantic rules for the existing virtual agent test sessions."""

import json

from tenant_linear_policy import TenantLinearError

FILTERS = ('channel', 'pipeline', 'stage', 'dialog_state')
MAX_CANDIDATES = 8


def validate(value):
    allowed = {'text', 'instructions', 'priority', 'limit', 'intake', *FILTERS}
    if not isinstance(value, dict) or set(value) - allowed:
        raise TenantLinearError('Invalid semantic trigger configuration.')
    result = {}
    for key, maximum in (('text', 700), ('instructions', 700), ('channel', 260),
                         ('pipeline', 120), ('stage', 120), ('dialog_state', 20)):
        field = value.get(key, '')
        if not isinstance(field, str) or len(field.strip()) > maximum:
            raise TenantLinearError('Invalid semantic trigger field.')
        result[key] = field.strip()
    if not result['text'] or (result['stage'] and not result['pipeline']):
        raise TenantLinearError('A condition and the pipeline for a selected stage are required.')
    if result['dialog_state'] not in {'', 'waiting', 'accepted', 'closed'}:
        raise TenantLinearError('Invalid dialogue state.')
    if result['channel']:
        provider, separator, channel = result['channel'].partition(':')
        if not separator or not channel or provider not in {'connect','kommo','tiktok','instagram','operator_widget'}:
            raise TenantLinearError('Invalid trigger source.')
    for key, minimum, maximum, default in (('priority', 0, 100, 50), ('limit', 0, 100, 1)):
        number = value.get(key, default)
        if type(number) is not int or not minimum <= number <= maximum:
            raise TenantLinearError('Invalid trigger priority or limit.')
        result[key] = number
    if value.get('intake') is not None:
        from tenant_ai_intake import INTENTS
        intent = value['intake']
        if not isinstance(intent, str) or intent not in INTENTS:
            raise TenantLinearError('Invalid intake intent.')
        result['intake'] = intent
    return result


def preview(rules, context, counts):
    candidates, decisions = [], []
    ordered = sorted(rules, key=lambda row: -row['condition']['semantic']['priority'])
    for row in ordered:
        rule = row['condition']['semantic']
        trigger_id = str(row['id'])
        item = {'id': trigger_id, 'name': row['name']}
        mismatch = next((key for key in FILTERS if rule[key] and rule[key] != context.get(key)), None)
        if mismatch:
            decisions.append({**item, 'reason': 'trigger_filter_' + mismatch})
        elif rule['limit'] and counts.get(trigger_id, 0) >= rule['limit']:
            decisions.append({**item, 'reason': 'trigger_limit'})
        elif len(candidates) >= MAX_CANDIDATES:
            decisions.append({**item, 'reason': 'trigger_preview_capacity'})
        else:
            candidates.append({**item, 'rule': rule, 'actions': row['actions'], 'version': row['version']})
    return candidates, decisions


def prompt_candidates(candidates):
    return [{'id': i['id'], 'condition': i['rule']['text'],
             'response_instructions': i['rule']['instructions'],
             **({'intake_intent': i['rule']['intake']} if i['rule'].get('intake') else {})}
            for i in candidates]


def interpret(response, candidates):
    """Accept only decisions about the exact rules selected by the server."""
    if not isinstance(response, str) or len(response) > 12000:
        return None, None
    try:
        output = json.loads(response)
    except (ValueError, RecursionError):
        return None, None
    if not isinstance(output, dict) or set(output) != {'reply', 'matched'}:
        return None, None
    reply, matched = output['reply'], output['matched']
    ids = {item['id'] for item in candidates}
    if (not isinstance(reply, str) or not reply.strip() or not isinstance(matched, list)
            or len(matched) > len(ids) or any(not isinstance(i, str) or i not in ids for i in matched)
            or len(set(matched)) != len(matched)):
        return None, None
    return reply, set(matched)
