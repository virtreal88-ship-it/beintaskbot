"""Server-minted comment source choices, never a Direct or browser capability."""
from dataclasses import dataclass
from time import time
from tenant_comment_ai_policy import COMMENT_SCOPES, catalog
from tenant_linear_policy import TenantLinearError

_SEAL=object()


@dataclass(frozen=True)
class Selection:
    seal: object
    tenant: str
    actor: int
    sources: tuple


async def verify(profile,authorized_source_cards):
    """Call only after verifying AI-management rights; transport outside DB locks."""
    import asyncio
    from tenant_comment_ai_source import capability

    if profile.get('role')!='owner' or profile.get('active') is not True:
        raise TenantLinearError('comment_sources_owner_required',403)
    async def check(card):
        try:
            evidence=await capability(profile,card['provider'],card['id'])
        except (TenantLinearError,KeyError):
            return None
        return tuple(evidence.items())
    candidates=[c for c in authorized_source_cards if c.get('provider') in COMMENT_SCOPES.values()]
    rows=await asyncio.gather(*[check(c) for c in candidates])
    now=int(time())
    return Selection(_SEAL,str(profile['tenant_id']),int(profile['telegram_id']),
                     tuple((now,row) for row in rows if row))


def _proof(current,selection,*,ready,now=None):
    if (ready is not True or type(selection) is not Selection or selection.seal is not _SEAL
            or current.get('role')!='owner' or current.get('active') is not True
            or selection.tenant!=str(current['tenant_id']) or selection.actor!=int(current['telegram_id'])):
        return ()
    now=int(time()) if now is None else now
    return tuple({**dict(row),'comment_agent_ready':True} for stamp,row in selection.sources
                 if 0<=now-stamp<=30)


def options(current,source_cards,selection,*,ready,now=None):
    return catalog(source_cards,_proof(current,selection,ready=ready,now=now))


def pin(current,scope,selection,*,ready,previous=None,reactivated=False,now=None):
    """Store server activation time and generation; same binding never backfills."""
    provider=COMMENT_SCOPES.get(scope.get('provider'))
    source=scope.get('channel_id')
    proof=next((item for item in _proof(current,selection,ready=ready,now=now)
      if item['provider']==provider and item['source_id']==source and item['connected']
      and item['comments_read'] and item['comments_reply']),None)
    if not proof:
        raise TenantLinearError('comment_source_unavailable',409)
    old=(previous or {})
    generation=proof['generation']
    if (not reactivated and old.get('provider')==scope['provider'] and old.get('channel_id')==source
            and old.get('comment_generation')==generation and type(old.get('comment_activated_at')) is int):
        activated=old['comment_activated_at']
    else:
        activated=int(time()) if now is None else now
    return {**scope,'comment_generation':generation,'comment_activated_at':activated}


def runtime_ready():
    """Deliberately false while provider dispatch and replay protection are unfinished."""
    return False


async def collect_for_editor(profile,options_data):
    if not runtime_ready() or options_data.get('scoped') or profile.get('role')!='owner':
        return [],None
    cards=options_data.get('external_channels') or []
    selection=await verify(profile,cards)
    return options(profile,cards,selection,ready=True),selection


async def verify_for_save(profile,patch):
    if not runtime_ready() or not isinstance(patch.get('scopes'),list) or not any(
            isinstance(s,dict) and s.get('provider') in COMMENT_SCOPES for s in patch['scopes']):
        return None
    import asyncio
    from tenant_ai_agents_store import configuration_options
    config=await asyncio.to_thread(configuration_options,profile)
    _,proof=await collect_for_editor(profile,config)
    return proof


def bind(cur,tenant,actor,scopes,proof,*,previous=()):
    """Recheck the live owner and source in the same transaction as agent save."""
    if not any(s.get('provider') in COMMENT_SCOPES for s in scopes):
        return scopes
    from tenant_scoped_access_store import read_access_profile
    from tenant_comment_ai_source import _target
    current=read_access_profile(cur,tenant,actor,lock=True)
    if not current or current.get('role')!='owner':
        raise TenantLinearError('comment_sources_owner_required',403)
    old={(s['provider'],s['channel_id']):s for s in previous if s.get('provider') in COMMENT_SCOPES}
    result=[]
    for row in scopes:
        provider=COMMENT_SCOPES.get(row.get('provider'))
        if provider:
            _target(current,provider,row['channel_id'])
            row=pin(current,row,proof,ready=runtime_ready(),previous=old.get((row['provider'],row['channel_id'])))
        result.append(row)
    return result


def reset_activation(scopes):
    now=int(time())
    return [{**row,'comment_activated_at':now} if row.get('provider') in COMMENT_SCOPES else row for row in scopes]
