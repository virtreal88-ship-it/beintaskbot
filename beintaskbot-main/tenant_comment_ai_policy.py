"""Pure admission for explicit public-comment sources, separate from Direct."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from tenant_linear_policy import TenantLinearError


def _id(value,limit):
    return isinstance(value,str) and bool(re.fullmatch(r'[0-9]{1,'+str(limit)+r'}',value))


@dataclass(frozen=True)
class Comment:
    provider: str
    generation: str
    publication: str
    comment: str
    body: str
    posted: int
    arrival: int | None
    pending_or_done: bool

    @property
    def revision(self):
        data=[self.provider,self.generation,self.publication,self.comment,
              self.posted,self.arrival,self.body]
        return sha256(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def target_fields(provider,generation,publication,comment):
    limits={'instagram':32,'tiktok':30}
    limit=limits.get(provider)
    if (not limit or not isinstance(generation,str) or not re.fullmatch(r'[a-f0-9-]{16,64}',generation)
            or not _id(publication,limit) or not _id(comment,limit)):
        raise TenantLinearError('comment_route_changed',409)

def observation(provider,generation,publication,comment,data):
    """Validate trusted gateway response against the server-issued identity."""
    target_fields(provider,generation,publication,comment)
    if (not isinstance(data,dict) or any(data.get(k)!=v for k,v in
                {'provider':provider,'generation':generation,'publication':publication,'comment':comment}.items())):
        raise TenantLinearError('comment_route_changed',409)
    body=data.get('body')
    posted=data.get('posted')
    arrival=data.get('arrival')
    pending=data.get('pending_or_done')
    if (not isinstance(body,str) or not body.strip() or len(body)>6000
            or type(posted) is not int or posted<=0
            or (arrival is not None and (type(arrival) is not int or arrival<=0))
            or type(pending) is not bool):
        raise TenantLinearError('comment_route_changed',409)
    return Comment(provider,generation,publication,comment,body,posted,arrival,pending)


def decision(current, *, selected, mode, trigger, authorized, staff_id=None, accepted_by=None,
             activated_at=None, now=None, generated=False, scheduled=True):
    """A draft never implies send permission; claim and mode are independent.

    `selected` must attest explicit per-comment-source activation for the exact
    enabled agent, not a Direct scope. `authorized` is fresh staff/source access
    (or fresh owner/source admission for automatic work).
    """
    if (type(current) is not Comment or authorized is not True or selected is not True
            or scheduled is not True or current.pending_or_done):
        return 'blocked'
    if current.provider not in ('instagram','tiktok'):
        return 'blocked'
    if mode=='manual' and trigger=='button' and staff_id is not None and accepted_by in (None,staff_id):
        return 'draft'
    if mode=='review' and trigger=='accepted' and staff_id is not None and staff_id==accepted_by:
        return 'draft'
    if (mode=='automatic' and trigger=='incoming' and accepted_by is None and current.arrival is not None
            and type(activated_at) is int and type(now) is int and activated_at<=current.posted<=now
            and now-current.posted<=3600):
        return 'send' if generated is True else 'generate'
    return 'blocked'


COMMENT_SCOPES={'instagram_comments':'instagram','tiktok_comments':'tiktok'}


def scope_for(scopes, provider, source):
    """Only an explicit virtual comment source opts in; never Direct or All."""
    if not source or provider not in COMMENT_SCOPES.values():
        return None
    matches=[row for row in (scopes or []) if isinstance(row,dict)
             and COMMENT_SCOPES.get(row.get('provider'))==provider
             and row.get('channel_id')==source and not row.get('pipeline_id') and not row.get('stage_id')
             and row.get('allow_group_messages') is not True]
    return matches[0] if len(matches)==1 else None


def catalog(connected, attestations):
    """Intersect visible source cards with real current comment capabilities.

    Attestations are Worker-verified current gateway records, not arbitrary
    browser options or a name-based inference from a provider.
    """
    by_key={(row.get('provider'),row.get('source_id')) for row in attestations
            if row.get('connected') is True and row.get('comments_read') is True
            and row.get('comments_reply') is True and row.get('comment_agent_ready') is True}
    entries=[]
    for name,provider in COMMENT_SCOPES.items():
        for card in connected:
            if card.get('provider')==provider and (provider,card.get('id')) in by_key:
                entries.append({'id':card['id'],'provider':name,'name':card.get('name') or provider})
    return entries
