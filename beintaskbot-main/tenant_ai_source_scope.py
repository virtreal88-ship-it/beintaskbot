"""Agent eligibility for a route already verified by its transport adapter."""
ALL = 'all_channels'
SUPPORTED = frozenset({'connect', 'kommo', 'tiktok', 'instagram', 'operator_widget'})


def rows(scopes):
    return [row for row in scopes if isinstance(row, dict)] if isinstance(scopes, list) else []


def all_channels(scopes):
    return any(row.get('provider') == ALL for row in rows(scopes))


def matching_scope(scopes, provider, channel, *, pipeline='', stage='', group=False):
    if provider not in SUPPORTED:
        return None
    channel = str(channel or '').strip().casefold()
    candidates = []
    for row in rows(scopes):
        if row.get('provider', 'kommo') != provider:
            continue
        selected = str(row.get('channel_id') or '').strip().casefold()
        if selected and selected != channel:
            continue
        if provider in {'tiktok', 'instagram', 'operator_widget'} and not selected:
            continue
        if group and (not selected or row.get('allow_group_messages') is not True):
            continue
        candidates.append(row)
    if provider == 'kommo' and (pipeline or stage):
        # Explicit deal-stage rules constrain this route in deal context.
        staged = [row for row in candidates if row.get('pipeline_id') or row.get('stage_id')]
        if staged:
            candidates = [row for row in staged if str(row.get('pipeline_id') or '') == str(pipeline)
                          and str(row.get('stage_id') or '') == str(stage)]
            if not candidates:
                return None
    if candidates:
        exact = next((row for row in candidates if row.get('channel_id')), None)
        chosen = exact or candidates[0]
        if provider == 'kommo' and not (pipeline or stage):
            # A stage instruction only belongs to a live, verified deal stage.
            return {**chosen, 'instructions': ''}
        return chosen
    if channel and not group and all_channels(scopes):
        instructions = ''
        if provider == 'kommo' and (pipeline or stage):
            rules = [row for row in rows(scopes)
                     if row.get('provider','kommo') in {'kommo','kommo_stage'} and row.get('stage_id')]
            matching = [row for row in rules if str(row.get('pipeline_id'))==str(pipeline)
                        and str(row.get('stage_id'))==str(stage)]
            if rules and not matching:
                return None
            versions = {row.get('instructions') or '' for row in matching}
            if len(versions)==1:
                instructions=versions.pop()
        return {'provider': provider, 'channel_id': channel, 'instructions': instructions}
    return None
