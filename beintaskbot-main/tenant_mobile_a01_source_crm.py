"""Bounded native CRM rows using the same exact source authorization as PWA."""
import os

from aiohttp import web
from psycopg.errors import UndefinedTable

from tenant_crm_native_tasks import NativeTaskAccessError
from tenant_external_dialog_documents import _independent
from tenant_linear_policy import TenantLinearError
from tenant_member_access import hidden_module_pages
from tenant_mobile_a01_login import Denied, HEADERS, PREFIX, bearer, lock_session, require_current
from tenant_mobile_a01_sources import (
    SOURCES, _context, _instagram_binding, _instagram_request, _marker, _open, _profile, _tiktok_binding,
)
from tenant_policy import TenantPolicy
from worker_crm_capacity import dialog_io

LIMIT = 12
KIND = {'contact': ('contacts', 'display_name'), 'company': ('companies', 'name'),
        'deal': ('deals', 'title'), 'task': ('tasks', 'text'), 'ticket': ('appeals', 'title')}


def _enabled():
    from tenant_mobile_a01_crm import enabled
    return enabled()


def _rows(cur, session, proof, kinds):
    # PWA's _route upserts even on list. Native GET uses the identical route
    # keys, but never materializes a source or rewrites contact evidence.
    cur.execute("""SELECT d.kind,d.id::text FROM saas_external_dialog_routes r
        JOIN saas_external_dialog_documents d ON (d.tenant_id,d.route_id)=(r.tenant_id,r.id)
        WHERE r.tenant_id=%s::uuid AND r.provider=%s AND r.account_id=%s::uuid
          AND r.thread_id=%s AND r.source_revision=%s AND r.peer_id=%s AND d.kind=ANY(%s::text[])
        ORDER BY d.kind,d.id LIMIT %s""",
        (session['tenant_id'], proof['provider'], proof['channel_id'], proof['conversation_id'],
         proof['source_revision'], proof['peer_id'], kinds, LIMIT*len(kinds)))
    return [(r['kind'],r['id']) for r in cur.fetchall()]


def _site(cur, session, key):
    from tenant_mobile_a01_source_actions import _widget_params
    from tenant_operator_widget_queue import authorized, attach_companies
    row, _, policy = authorized(cur, session, _widget_params(key), waiting=False)
    attach_companies(cur, policy, key[0], [row], details=True)
    # Never use Operator's account-number fallback as a company name.
    refs = [('company', str(row['crm_company_id']))] if row.get('company_status') == 'linked' else []
    return row.get('title'), refs


def _instagram(cur, session, key, proof):
    from tenant_external_dialog_documents import _principal
    source, current = _instagram_binding(cur, session)
    if (source != key[0] or proof['conversation_id'] != key[1] or proof['source_revision'] != key[2]):
        raise Denied(404)
    _principal(cur, current, proof)
    return 'Instagram', _rows(cur, session, proof, list(KIND))


def _tiktok(cur, session, key):
    from tenant_dialog_company_binding import feature_for
    from tenant_dialog_company_set import read_set
    from tenant_zernio_company import enabled, scoped_route
    from tenant_zernio_contact import enabled as contact_enabled, _linked, _route_key
    from tenant_zernio_task_origin import authorize
    cfg, _ = _tiktok_binding(cur, session)
    if [cfg.source_id,cfg.incarnation] != key[:2]:
        raise Denied(404)
    proof = authorize(cur, session, dict(kind='dialog', provider='tiktok', lead_id=0,
        channel_id=key[0], conversation_id=key[2], source_revision=key[3]))
    from tenant_mobile_a01_crm import _optional
    refs = _optional(cur, lambda: _rows(cur, session, proof, ['task','deal'])) or []
    if contact_enabled(os.environ):
        linked = _optional(cur, lambda: _linked(cur, _route_key(cfg,key[2])))
        if linked and not linked['archived_at']:
            refs.append(('contact',linked['id']))
    if enabled(os.environ) and feature_for(_profile(cur, session)):
        selection = _optional(cur, lambda: read_set(cur,session['tenant_id'],scoped_route(cfg,key[2])))
        if selection and selection.active:
            # Only a real CRM UUID, never an Operator account as an ID.
            company = selection.active.company
            if company.id and not company.account:
                refs.append(('company',company.id))
    return 'TikTok', refs


def project(connect, scope, token, session, source, key, proof):
    from tenant_mobile_a01_crm import _optional, _phone_digits, _safe
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='1s'")
        cur.execute("SET LOCAL statement_timeout='5s'")
        if lock_session(cur,scope,token) != session or not _enabled():
            raise Denied(404)
        if 'dialogs' in hidden_module_pages(TenantPolicy(_profile(cur,session))):
            raise Denied(404)
        try:
            if source == 'site':
                title, refs = _site(cur,session,key)
            elif source == 'instagram':
                title, refs = _instagram(cur,session,key,proof)
            else:
                title, refs = _tiktok(cur,session,key)
        except UndefinedTable:
            raise Denied(404) from None
        sections = {name: [] for name, _ in KIND.values()}
        for kind, ident in dict.fromkeys(refs):
            name, label = KIND[kind]
            if len(sections[name]) >= LIMIT:
                continue
            try:
                row = _optional(cur,lambda: _independent(cur,session['tenant_id'],session['telegram_id'],kind,ident))
            except NativeTaskAccessError as error:
                if error.status not in (403,404):
                    raise
                continue
            if not row:
                continue
            text = _safe(row.get(label))
            if not text:
                continue
            item = {'key': _marker(scope,token,'source-crm',[source,key,kind,str(ident)]),'title':text}
            if row.get('status') and kind in ('task','ticket'):
                item['status'] = _safe(row['status'],limit=80)
            if kind == 'contact':
                item.update(selected=True, phone=_phone_digits(row.get('phone'))[0])
            sections[name].append(item)
        contacts = sections['contacts']
        require_current(scope)
        return dict(schema=1, client={'title':_safe(title) or 'Site',
                   'phone': contacts[0]['phone'] if len(contacts)==1 else ''},
                    sections=sections,contact_bound=len(contacts)==1,
                    contact_conflict=len(contacts)>1,partial=False)


def register_source_crm(app, *, gate, connect):
    @gate
    async def source_crm(request, scope):
        source = request.match_info['source']
        if source not in SOURCES or not _enabled():
            raise Denied(404)
        if request.query:
            raise Denied(400)
        token = bearer(request)
        key = _open(scope,token,source,'dialog',request.match_info['handle'])
        if not isinstance(key,list) or len(key)!=(4 if source=='tiktok' else 3):
            raise Denied(404)
        session,binding = await dialog_io.run(_context,connect,scope,token,source)
        if (key[:2] if source=='tiktok' else key[0]) != binding:
            raise Denied(404)
        proof = None
        if source == 'instagram':
            from tenant_external_dialog_route import attest
            origin = dict(provider=source,channel_id=binding,conversation_id=key[1],lead_id=0)
            raw = await _instagram_request(session, {'known':key[1],'proof':'1'})
            proof = attest(origin,raw)
        view = await dialog_io.run(project,connect,scope,token,session,source,key,proof)
        if await dialog_io.run(_context,connect,scope,token,source) != (session,binding):
            raise Denied(404)
        return web.json_response(view,headers=HEADERS)

    app.router.add_get(PREFIX+'/sources/{source}/dialogs/{handle}/crm',source_crm,allow_head=False)
