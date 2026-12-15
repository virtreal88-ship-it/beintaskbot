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


def integration_card_available(profile):
    # Only the configured workspace owner sees this server-managed card. Do
    # not make outbound requests or place connection settings in /me.
    if profile.get('role') != 'owner':
        return False
    cfg = pilot()
    return bool(cfg and cfg.tenant == str(profile.get('tenant_id')))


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


def employee_routes():
    """Explicit provider-user to approved CRM members and one Connect channel."""
    try:
        entries=json.loads(os.environ.get('BEINONE_MOIZVONKI_EMPLOYEE_ROUTES','{}'))
        if not isinstance(entries,dict) or len(entries)>200:
            return {}
        routes={}
        for ref, target in entries.items():
            if (not re.fullmatch(r'user:[1-9][0-9]{0,18}',ref) or not isinstance(target,dict)):
                return {}
            if set(target)=={'employee','channel'}:
                staff=[target['employee']]
            elif set(target)=={'employees','channel'} and isinstance(target['employees'],list):
                staff=target['employees']
            else:
                return {}
            if (not 1<=len(staff)<=16 or any(type(actor) is not int or not 0<actor<2**63 for actor in staff)
                    or len(set(staff))!=len(staff)):
                return {}
            routes[ref]=(frozenset(staff),str(UUID(target['channel'])))
        return routes
    except (TypeError, ValueError, AttributeError):
        return {}


def _route_refs(cur,cfg,actor,channel=None,*,owner=False):
    routes=employee_routes()
    eligible={ref:{(employee,source) for employee in staff if owner or employee==actor}
              for ref,(staff,source) in routes.items() if channel is None or source==str(channel)}
    eligible={ref:pairs for ref,pairs in eligible.items() if pairs}
    if not eligible:
        return []
    pairs=set().union(*eligible.values())
    cur.execute("""SELECT ds.employee_id,ds.source_id::text AS channel
        FROM saas_dialog_source_members ds
        JOIN saas_tenant_members m ON (m.tenant_id,m.telegram_id)=(ds.tenant_id,ds.employee_id)
        JOIN saas_connect_channels ch ON (ch.tenant_id,ch.connect_channel_id)=(ds.tenant_id,ds.source_id)
        WHERE ds.tenant_id=%s::uuid AND ds.provider='connect' AND m.active AND ch.active
        AND ds.employee_id=ANY(%s::bigint[]) AND ds.source_id=ANY(%s::uuid[])""",
        (cfg.tenant,sorted({pair[0] for pair in pairs}),sorted({pair[1] for pair in pairs})))
    active={(row['employee_id'],row['channel']) for row in cur.fetchall()}
    return [ref for ref,pairs in eligible.items() if pairs & active]


def _customer(cur,cfg,actor,contact_id):
    from tenant_crm_native_access import current_access,locked_resource,CRMAccessError
    try:
        profile=current_access(cur,cfg.tenant,actor,'customers','view')
        contact=locked_resource(cur,profile,'customers','view','saas_crm_native_contacts',cfg.tenant,contact_id) if profile else None
        if not contact or contact.get('archived_at'):
            raise ProviderAccessError('not_available')
        phone=normalize_phone(contact.get('phone'),azerbaijan=cfg.az)
    except (CRMAccessError,CallEventError):
        raise ProviderAccessError('not_available') from None
    if _match_contact(cur,cfg.tenant,phone,azerbaijan=cfg.az)!=str(contact['id']):
        raise ProviderAccessError('not_available')
    return phone,profile.get('role')=='owner'


def _contact_read(cfg,session,contact_id,call_id=None,before=None):
    from tenant_platform_core import _connect
    actor=int(session['telegram_id'])
    if str(session.get('tenant_id'))!=cfg.tenant:
        raise ProviderAccessError('not_available')
    with _connect() as conn,conn.cursor() as cur:
        phone,owner=_customer(cur,cfg,actor,contact_id)
        refs=[] if owner else _route_refs(cur,cfg,actor)
        scope=(cfg.tenant,cfg.connection,contact_id,phone,owner,refs)
        predicate="""tenant_id=%s::uuid AND connection_id=%s::uuid AND contact_id=%s::uuid
            AND customer_phone=%s AND (%s OR employee_ref=ANY(%s::text[]))"""
        if call_id:
            cur.execute(f"""SELECT external_id FROM saas_moizvonki_calls WHERE {predicate}
                AND id=%s::uuid AND status='answered' AND recording_available""",(*scope,call_id))
            row=cur.fetchone()
            if not row:
                raise ProviderAccessError('not_available')
            return row['external_id']
        clause=' AND (occurred_at,id)<(%s::timestamptz,%s::uuid)' if before else ''
        cur.execute(f"""SELECT id,occurred_at,direction,status,duration_seconds,recording_available
            FROM saas_moizvonki_calls WHERE {predicate}{clause}
            ORDER BY occurred_at DESC,id DESC LIMIT 31""",(*scope,*(before or ())))
        rows=cur.fetchall()
        calls=[dict(row,id=str(row['id']),occurred_at=row['occurred_at'].isoformat(),
                    recording_available=bool(row['recording_available'] and cfg.hosts)) for row in rows[:30]]
        next_before=[calls[-1]['occurred_at'],calls[-1]['id']] if len(rows)>30 else None
        return {'calls':calls,'next_before':next_before}


def timeline(cur, cfg, actor, route, *, low=None, high=None, owner=False):
    contact = actionable_contact(cur, cfg, actor, route)
    if not contact:
        return []
    try:
        phone=normalize_phone(contact.get('phone'),azerbaijan=cfg.az)
    except CallEventError:
        return []
    if _match_contact(cur,cfg.tenant,phone,azerbaijan=cfg.az)!=str(contact['id']):
        return []
    refs=_route_refs(cur,cfg,actor,route.get('channel_id'),owner=owner)
    if not refs:
        return []
    cur.execute("""SELECT id,occurred_at,direction,status,duration_seconds,recording_available
        FROM saas_moizvonki_calls WHERE tenant_id=%s::uuid AND connection_id=%s::uuid
        AND contact_id=%s::uuid AND customer_phone=%s AND employee_ref=ANY(%s::text[])
        AND (%s::timestamptz IS NULL OR occurred_at >= %s)
        AND (%s::timestamptz IS NULL OR occurred_at < %s)
        ORDER BY occurred_at DESC,id DESC LIMIT 100""",
        (cfg.tenant,cfg.connection,contact['id'],phone,refs,low,low,high,high))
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
        refs=_route_refs(cur,cfg,actor,route['channel_id'],owner=policy.profile.get('role')=='owner')
        cur.execute("""SELECT external_id,customer_phone FROM saas_moizvonki_calls
            WHERE tenant_id=%s::uuid AND connection_id=%s::uuid AND contact_id=%s::uuid
            AND id=%s::uuid AND status='answered' AND recording_available AND employee_ref=ANY(%s::text[])""",
            (cfg.tenant,cfg.connection,contact['id'],call_id,refs))
        row = cur.fetchone()
        try:
            phone=normalize_phone(contact.get('phone'),azerbaijan=cfg.az)
        except CallEventError:
            raise ProviderAccessError('not_available') from None
        if row and phone==row['customer_phone'] and _match_contact(cur,cfg.tenant,phone,azerbaijan=cfg.az)==str(contact['id']):
            return row['external_id']
        raise ProviderAccessError('not_available')
