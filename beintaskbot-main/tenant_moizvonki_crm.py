"""Fail-closed deployment-managed connector, scoped to one pilot workspace."""
from dataclasses import dataclass
from functools import lru_cache
import json
import os
import re
from urllib.parse import urlsplit
from uuid import UUID

from tenant_moizvonki_provider import ProviderAccessError
from tenant_moizvonki_calls import CallEventError, _match_contact, normalize_phone


@dataclass(frozen=True)
class Pilot:
    tenant: str
    connection: str
    account: str
    digest: str
    api_url: str
    username: str
    hosts: tuple
    az: bool


def operator_secret():
    ciphertext=os.environ.get('BEINONE_MOIZVONKI_SECRET','')
    if not ciphertext:
        return {}
    return _open_operator_secret(ciphertext)


@lru_cache(maxsize=1)
def _open_operator_secret(ciphertext):
    # Fail closed for an installed but malformed sealed envelope. Never log
    # this object, its encoding, or the secret used to decrypt it.
    from tenant_platform_core import _fernet
    try:
        reply=json.loads(_fernet().decrypt(ciphertext.encode()))
        if (set(reply)=={'username','api_key','proof'}
                and all(isinstance(v,str) and 0<len(v)<=254 for v in reply.values())):
            return reply
    except Exception:
        pass
    return None


def pilot():
    try:
        raw = json.loads(os.environ.get('BEINONE_MOIZVONKI_PILOT', 'null'))
        if not isinstance(raw, dict):
            return None
        tenant, connection = (str(UUID(raw[x])) for x in ('tenant', 'connection'))
        api = raw['api_url']
        parsed = urlsplit(api)
        host = parsed.hostname
        if (not host or not re.fullmatch(r'[a-z0-9-]+\.moizvonki\.ru', host)
                or api != 'https://' + host + '/api/v1'):
            return None
        account=raw.get('account','')
        secret=operator_secret()
        if secret is None:
            return None
        username=secret.get('username') or os.environ.get('BEINONE_MOIZVONKI_API_USER','').strip() or raw.get('username')
        if (not isinstance(account, str) or (account and not re.fullmatch(r'[1-9][0-9]{0,18}',account))
                or not isinstance(raw['digest'], str) or not re.fullmatch(r'[0-9a-f]{64}', raw['digest'])
                or not isinstance(username, str) or not 0 < len(username) <= 254
                or type(raw.get('az', False)) is not bool
                or not isinstance(raw.get('recording_hosts', []), list)
                or len(raw.get('recording_hosts', [])) > 12):
            return None
        hosts = tuple(raw.get('recording_hosts', []))
        if any(not isinstance(h, str) or not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+', h) for h in hosts):
            return None
        return Pilot(tenant, connection, account, raw['digest'], api, username, hosts, raw.get('az', False))
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def actionable_contact(cur, cfg, actor, route):
    from tenant_crm_native_access import current_access, locked_resource, CRMAccessError
    from tenant_dialog_crm_relations import _saved_dialog_contact
    if route['provider'] != 'connect' or not route.get('conversation_id') or route['conversation_id'].endswith('@g.us'):
        return None
    linked = _saved_dialog_contact(cur, cfg.tenant, route)
    if not linked or linked.get('conflict'):
        return None
    try:
        profile = current_access(cur, cfg.tenant, actor, 'customers', 'view')
        if profile is not None:
            return locked_resource(cur, profile, 'customers', 'view', 'saas_crm_native_contacts',
                                   cfg.tenant, linked['contact_id'])
    except CRMAccessError:
        return None
    return None


def timeline(cur, cfg, actor, route, *, low=None, high=None):
    contact = actionable_contact(cur, cfg, actor, route)
    if not contact:
        return []
    try:
        phone=normalize_phone(contact.get('phone'),azerbaijan=cfg.az)
    except CallEventError:
        return []
    if _match_contact(cur,cfg.tenant,phone,azerbaijan=cfg.az)!=str(contact['id']):
        return []
    cur.execute("""SELECT id,occurred_at,direction,status,duration_seconds,recording_available
        FROM saas_moizvonki_calls WHERE tenant_id=%s::uuid AND connection_id=%s::uuid
        AND contact_id=%s::uuid AND customer_phone=%s AND (%s::timestamptz IS NULL OR occurred_at >= %s)
        AND (%s::timestamptz IS NULL OR occurred_at < %s)
        ORDER BY occurred_at DESC,id DESC LIMIT 100""",
        (cfg.tenant,cfg.connection,contact['id'],phone,low,low,high,high))
    return [{'id': str(row['id']), 'source': 'moizvonki', 'direction': 'system',
             'message_type': 'moizvonki_call', 'happened_at': row['occurred_at'].isoformat(),
             'moizvonki_call': {'direction':row['direction'],'status':row['status'],
                                'duration_seconds':row['duration_seconds'],
                                'recording_available':bool(row['recording_available'] and cfg.hosts)}}
            for row in cur.fetchall()]


def playback_authority(cfg, session, route, call_id):
    from tenant_operator_access import access, assert_route
    from tenant_platform_core import _connect
    with _connect() as conn, conn.cursor() as cur:
        tenant, actor, policy = access(cur, session, 'dialogs')
        if str(tenant) != cfg.tenant or route.get('provider') != 'connect':
            raise ProviderAccessError('not_available')
        selected = assert_route(cur, tenant, policy, 'connect', route['conversation_id'],
                                route['channel_id'], route['lead_id'])
        if selected.get('conversation_kind') == 'group':
            raise ProviderAccessError('not_available')
        contact = actionable_contact(cur, cfg, actor, route)
        if not contact:
            raise ProviderAccessError('not_available')
        cur.execute("""SELECT external_id,customer_phone FROM saas_moizvonki_calls
            WHERE tenant_id=%s::uuid AND connection_id=%s::uuid AND contact_id=%s::uuid
            AND id=%s::uuid AND status='answered' AND recording_available""",
            (cfg.tenant,cfg.connection,contact['id'],call_id))
        row = cur.fetchone()
        try:
            phone=normalize_phone(contact.get('phone'),azerbaijan=cfg.az)
        except CallEventError:
            raise ProviderAccessError('not_available') from None
        if row and phone==row['customer_phone'] and _match_contact(cur,cfg.tenant,phone,azerbaijan=cfg.az)==str(contact['id']):
            return row['external_id']
        raise ProviderAccessError('not_available')
