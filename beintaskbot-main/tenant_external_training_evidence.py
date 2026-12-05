"""Typed bridge from an attested external window to knowledge-case evidence.

No external row is written into the local CRM message table. Raw provider text
is discarded after redaction and does not appear in the persisted evidence
manifest. Review must obtain the same authorized window again.
"""
from dataclasses import dataclass
import re
import uuid
from types import MappingProxyType
from typing import Mapping

from tenant_knowledge_candidates_policy import MAX_CONTEXT, redact
from tenant_knowledge_candidates_store import digest
from tenant_linear_policy import TenantLinearError

_ANCHOR_FIELDS = (
    'tenant','actor','provider','channel_id','conversation_id','source_revision',
    'acceptance_id','accepted_us','work_revision','agent_id','agent_version',
    'assignment_id','assignment_revision','cutoff_us',
)
_SEAL = object()


@dataclass(frozen=True)
class ExternalEvidence:
    _capability: object
    anchor: Mapping
    messages: tuple
    refs: tuple
    window_digest: str

    def saved_manifest(self):
        if self._capability is not _SEAL:
            raise TenantLinearError('training_window_unavailable',409)
        return {'schema':1,'anchor':dict(self.anchor),'refs':[dict(r) for r in self.refs],
                'window_digest':self.window_digest}


def _seal_instagram(captured, *, names=()):
    """Accept only the already-authorized output of the private Instagram adapter."""
    anchor=captured['anchor']
    if (set(anchor)!=set(_ANCHOR_FIELDS) or anchor['provider']!='instagram'
            or not re.fullmatch(r'[a-f0-9]{64}',anchor['source_revision'])):
        raise TenantLinearError('training_window_unavailable',409)
    scope=[anchor[key] for key in ('provider','channel_id','conversation_id','source_revision')]
    namespace=uuid.UUID(anchor['tenant'])
    messages=[]
    refs=[]
    size=0
    for i,row in enumerate(captured['messages'],1):
        body=row['body']
        if len(body)>60000:
            raise TenantLinearError('training_window_unavailable',413)
        # Provider IDs are never sent to the model or treated as local message IDs.
        ref_id=str(uuid.uuid5(namespace,digest(['external-training',*scope,row['id']])))
        clean=redact(body,names,max_chars=60000)
        size+=len(clean.encode())
        if size>MAX_CONTEXT:
            raise TenantLinearError('training_window_unavailable',413)
        role=row['role']
        messages.append({'ref':f'm{i}','role':role,'text':clean})
        refs.append({'id':ref_id,'provider':anchor['provider'],'channel_id':anchor['channel_id'],
                     'role':role,'timestamp_us':row['ts'],'first_seen_us':row['first_seen_us'],
                     'message_digest':digest([*scope,row['id'],role,body])})
    if not any(r['role']=='customer' for r in refs):
        raise TenantLinearError('training_window_unavailable',409)
    return ExternalEvidence(_SEAL,MappingProxyType(dict(anchor)),
                            tuple(MappingProxyType(m) for m in messages),
                            tuple(MappingProxyType(r) for r in refs),captured['digest'])


async def instagram_snapshot(profile,data,*,cutoff=None,names=()):
    from tenant_instagram_training_capture import capture
    fresh=await capture(profile,data,cutoff=cutoff)
    return _seal_instagram(fresh,names=names)


def verify_saved_manifest(saved, fresh):
    if type(fresh) is not ExternalEvidence or fresh.saved_manifest()!=saved:
        raise TenantLinearError('training_window_changed',409)
    return fresh
