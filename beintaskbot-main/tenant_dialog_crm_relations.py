"""Lazy, ACL-scoped CRM relationships for operator dialogues and deals.

Only exact saved IDs and normalized full phone numbers are used. This module
never changes a provider conversation address or creates a CRM link while
reading.
"""
from __future__ import annotations

import re
import uuid

from kommo_phone_duplicates import normalize_phone, variants
from tenant_crm_native_access import (CRMAccessError, action_columns, current_access,
    locked_resource, public_row, scoped_sql)
from tenant_linear_policy import TenantLinearError
from tenant_operator_access import access, assert_route
from tenant_platform import _connect


PAGE_SIZE = 100
_BINDING_NOT_READ = object()


def _optional(cur, savepoint, label, action, errors):
    """Keep independent source failures from aborting the remaining reads."""
    cur.execute('SAVEPOINT '+savepoint)
    try:
        result=action()
        cur.execute('RELEASE SAVEPOINT '+savepoint)
        return result
    except Exception:
        cur.execute('ROLLBACK TO SAVEPOINT '+savepoint)
        cur.execute('RELEASE SAVEPOINT '+savepoint)
        errors[label]='Источник временно недоступен.'
        return []


def _phone_digits(value):
    try:
        canonical = normalize_phone(str(value or ''))
    except (TypeError, ValueError):
        return '', []
    return canonical, sorted({re.sub(r'\D', '', item) for item in variants(canonical)})


def _route(cur, profile, data, *, action='view'):
    provider = str(data.get('provider') or '')
    lead = data.get('lead_id')
    channel = str(data.get('channel_id') or '')
    conversation = str(data.get('conversation_id') or '')
    if provider not in {'connect', 'kommo'} or len(channel) > 256 or len(conversation) > 256:
        raise TenantLinearError('Диалог не найден.', 404)
    if provider == 'connect':
        if not channel or not conversation or len(conversation) > 240:
            raise TenantLinearError('Диалог не найден.', 404)
        try:
            channel = str(uuid.UUID(channel))
            lead = int(lead)
            if lead <= 0:
                raise ValueError
        except (ValueError, TypeError, AttributeError):
            raise TenantLinearError('Диалог не найден.', 404) from None
    else:
        try:
            lead = int(lead)
            if lead <= 0 or lead >= 2**63:
                raise ValueError
        except (ValueError, TypeError, OverflowError):
            raise TenantLinearError('Диалог не найден.', 404) from None
    tenant, actor, policy = access(cur, profile, 'dialogs', action)
    owner_overview = False
    try:
        visible = assert_route(cur, tenant, policy, provider, conversation, channel, lead, action=action)
    except TenantLinearError as error:
        if (error.status != 404 or provider != 'connect' or action != 'view'
                or data.get('lookup_phone') or policy.profile.get('role') != 'owner'):
            raise
        # Use the same exact, read-only owner overview as dialogue history.
        visible = assert_route(cur, tenant, policy, provider, conversation, channel, lead,
                               action='view', owner_overview=True)
        owner_overview = True
    return tenant, actor, policy, {**visible, 'provider': provider, 'lead_id': lead,
        'channel_id': channel, 'conversation_id': conversation, 'owner_overview_read_only': owner_overview}


def _saved_dialog_contact(cur, tenant, route):
    cur.execute("""SELECT m.contact_id::text AS contact_id,m.customer_phone
        FROM saas_crm_native_dialog_contacts m
        JOIN saas_crm_native_contacts c ON c.tenant_id=m.tenant_id AND c.id=m.contact_id
          AND c.archived_at IS NULL
        WHERE m.tenant_id=%s::uuid AND m.provider=%s AND m.lead_id=%s
          AND m.channel_id=%s AND m.conversation_id=%s""",
        (tenant,route['provider'],route['lead_id'],route['channel_id'],route['conversation_id']))
    explicit = cur.fetchone()
    legacy = None
    if route['provider'] == 'connect':
        cur.execute("""SELECT l.contact_id::text AS contact_id,c.phone AS customer_phone
            FROM saas_crm_native_contact_conversations l
            JOIN saas_crm_native_contacts c ON c.tenant_id=l.tenant_id AND c.id=l.contact_id
              AND c.archived_at IS NULL
            WHERE l.tenant_id=%s::uuid AND l.provider='connect' AND l.channel_id=%s::uuid
              AND l.conversation_id=%s""",
            (tenant,route['channel_id'],route['conversation_id']))
        legacy = cur.fetchone()
    if explicit and legacy and (str(explicit['contact_id']) != str(legacy['contact_id'])
            or _phone_digits(explicit['customer_phone'])[0] != _phone_digits(legacy['customer_phone'])[0]):
        return {'conflict': True}
    return explicit or legacy


def _contact_view_scope(cur, tenant, actor, alias):
    try:
        profile = current_access(cur, tenant, actor, 'customers', 'view')
    except CRMAccessError:
        return 'FALSE', []
    return scoped_sql(profile, 'customers', 'view', alias)


def _visible_saved_contact(cur, tenant, profile, binding):
    where, args = scoped_sql(profile, 'customers', 'view', 'c')
    cur.execute(f"""SELECT c.id::text AS id,c.display_name,c.phone,c.company_id::text AS company_id,
          co.name AS company_name
        FROM saas_crm_native_contacts c
        LEFT JOIN saas_crm_native_companies co ON co.tenant_id=c.tenant_id AND co.id=c.company_id
          AND co.archived_at IS NULL
        WHERE c.tenant_id=%s::uuid AND c.id=%s::uuid AND c.archived_at IS NULL AND ({where})""",
        [tenant, binding['contact_id'], *args])
    return cur.fetchone()


def _verified_phone(cur, tenant, route):
    if route['provider'] == 'connect':
        from tenant_connect_direct_identity import direct_identity, verified_phone_jid
        from tenant_connect_identity import conflicted
        if (not direct_identity(route['conversation_id']) or route.get('conversation_kind') == 'group'
                or conflicted(cur,tenant,route['channel_id'],route['conversation_id'])):
            return ''
        return verified_phone_jid(cur,tenant,route['channel_id'],route['conversation_id']).split('@',1)[0]
    return str(route.get('phone') or '')


def _dialog_company(cur, tenant, actor, policy, route):
    try:
        from tenant_dialog_company_binding import read_dialogue_binding
        return read_dialogue_binding(cur,tenant,actor,policy,route) or {}
    except (TenantLinearError, CRMAccessError):
        return {}


def _contact_rows(cur, tenant, profile, phone_numbers, *, company_id=None):
    where, args = scoped_sql(profile,'customers','view','c')
    phone_filter = ""
    phone_args = []
    if phone_numbers:
        phone_filter = "OR regexp_replace(c.phone,'[^0-9]','','g')=ANY(%s::text[])"
        phone_args = [phone_numbers]
    company_filter = "OR c.company_id=%s::uuid" if company_id else ""
    company_args = [company_id] if company_id else []
    cur.execute(f"""SELECT c.id::text AS id,c.display_name,c.phone,c.company_id::text AS company_id,
          co.name AS company_name
        FROM saas_crm_native_contacts c
        LEFT JOIN saas_crm_native_companies co ON co.tenant_id=c.tenant_id AND co.id=c.company_id
          AND co.archived_at IS NULL
        WHERE c.tenant_id=%s::uuid AND c.archived_at IS NULL AND ({where})
          AND ((%s::text[] IS NOT NULL AND regexp_replace(c.phone,'[^0-9]','','g')=ANY(%s::text[]))
            {company_filter})
        ORDER BY c.display_name,c.id LIMIT %s""",
        [tenant,*args,phone_numbers or [],phone_numbers or [],*company_args,PAGE_SIZE])
    return cur.fetchall()



def _company_candidates(cur, tenant, actor, company_ids):
    if not company_ids:
        return []
    try:
        profile=current_access(cur,tenant,actor,'companies','view')
        where,args=scoped_sql(profile,'companies','view','co')
        cur.execute(f"""SELECT co.id::text AS id,co.name FROM saas_crm_native_companies co
          WHERE co.tenant_id=%s::uuid AND co.archived_at IS NULL AND ({where})
            AND co.id=ANY(%s::uuid[]) ORDER BY lower(co.name),co.id LIMIT %s""",
          [tenant,*args,sorted(company_ids),PAGE_SIZE])
        return [dict(row) for row in cur.fetchall()]
    except CRMAccessError:
        return []
    except Exception:
        return []

def _native_deals(cur, tenant, profile, contact_ids, phone_numbers, company_id, route):
    where, args = scoped_sql(profile,'deals','view','d')
    conditions = []
    relargs = []
    if contact_ids:
        conditions.append('d.contact_id=ANY(%s::uuid[])'); relargs.append(contact_ids)
    if company_id:
        conditions.append('d.company_id=%s::uuid'); relargs.append(company_id)
        # A deal may be linked through a company contact even when its own
        # company_id is empty. Require contact-directory visibility for this
        # second path; scoped deal access still applies to every returned deal.
        try:
            company_contact_profile=current_access(cur,tenant,profile.get('telegram_id'),'customers','view')
            company_contact_scope,company_contact_args=scoped_sql(company_contact_profile,'customers','view','cc')
            conditions.append(f"EXISTS (SELECT 1 FROM saas_crm_native_contacts cc WHERE cc.tenant_id=d.tenant_id              AND cc.id=d.contact_id AND cc.archived_at IS NULL AND cc.company_id=%s::uuid AND ({company_contact_scope}))")
            relargs.extend([company_id,*company_contact_args])
        except CRMAccessError:
            pass
    if phone_numbers:
        conditions.append("regexp_replace(d.dialog_phone,'[^0-9]','','g')=ANY(%s::text[])"); relargs.append(phone_numbers)
    if route['provider']=='connect' and route.get('channel_id'):
        conditions.append('(d.channel_id=%s::uuid AND d.conversation_id=%s)')
        relargs.extend([route['channel_id'],route['conversation_id']])
    if not conditions:
        return []
    contact_scope, contact_args = scoped_sql(profile,'customers','view','c')
    columns, action_args = action_columns(profile,'deals','d')
    cur.execute(f"""SELECT d.id::text AS id,d.title,d.pipeline_id,p.name AS pipeline_name,
          d.stage_id,s.name AS stage_name,d.responsible_id,m.display_name AS responsible_name,
          c.id::text AS contact_id,c.display_name AS contact_name,
          d.company_id::text AS company_id,co.name AS company_name,d.channel_id::text AS channel_id,
          d.conversation_id,d.created_at,d.updated_at {columns}
        FROM saas_crm_native_deals d
        LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=d.tenant_id AND c.id=d.contact_id
          AND c.archived_at IS NULL AND ({contact_scope})
        LEFT JOIN saas_crm_native_companies co ON co.tenant_id=d.tenant_id AND co.id=d.company_id
          AND co.archived_at IS NULL
        LEFT JOIN saas_tenant_pipelines p ON p.tenant_id=d.tenant_id AND p.pipeline_id=d.pipeline_id
        LEFT JOIN saas_tenant_pipeline_stages s ON s.tenant_id=d.tenant_id
          AND s.pipeline_id=d.pipeline_id AND s.stage_id=d.stage_id
        LEFT JOIN saas_tenant_members m ON m.tenant_id=d.tenant_id AND m.telegram_id=d.responsible_id
        WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL AND ({where})
          AND ({' OR '.join(conditions)})
        ORDER BY d.updated_at DESC,d.id LIMIT %s""",
        [*action_args,*contact_args,tenant,*args,*relargs,PAGE_SIZE])
    result=[]
    for raw in cur.fetchall():
        row=public_row(raw)
        matched_company=bool(company_id and str(row.get('company_id') or '')==str(company_id))
        matched_contact=bool(row.get('contact_id') and row['contact_id'] in contact_ids)
        row.update(source='Beintaskbot',relation='company' if matched_company and not matched_contact else 'contact')
        result.append(row)
    return result


def _kommo_deals(cur, tenant, policy, contact_ids, company_id, phone_numbers):
    from tenant_crm_relation_identity import current_binding
    from tenant_deal_dialog_candidates import allowed_kommo
    from tenant_kommo_board_provenance import revisions
    binding=current_binding(cur,tenant)
    if not binding or not policy.kommo_access():
        return []
    external_contacts=[]; external_companies=[]
    for entity,ids,target in (('contact',contact_ids,external_contacts),('company',[company_id] if company_id else [],external_companies)):
        if not ids: continue
        cur.execute("""SELECT external_id FROM saas_crm_relation_identities
          WHERE tenant_id=%s::uuid AND provider='kommo' AND entity_type=%s
            AND account_id=%s AND connection_generation=%s AND internal_id=ANY(%s::uuid[])""",
          (tenant,entity,binding.account_id,binding.connection_generation,ids))
        target.extend(str(row['external_id']) for row in cur.fetchall())
    predicates=[]; args=[]
    if external_contacts:
        predicates.append("raw#>'{_embedded,contacts}' @> jsonb_build_array(jsonb_build_object('id',%s::bigint))")
        # Keep multiple contacts bounded and query each value as one array below.
        predicates[-1]="EXISTS (SELECT 1 FROM jsonb_array_elements(COALESCE(raw#>'{_embedded,contacts}','[]'::jsonb)) x WHERE x->>'id'=ANY(%s::text[]))"
        args.append(external_contacts)
    if external_companies:
        predicates.append("COALESCE(raw->>'company_id',raw#>>'{_embedded,company,id}')=ANY(%s::text[])")
        args.append(external_companies)
    if phone_numbers:
        predicates.append("regexp_replace(phone,'[^0-9]','','g')=ANY(%s::text[])")
        args.append(phone_numbers)
    if not predicates:
        return []
    cur.execute(f"""SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND deleted_at IS NULL
        AND ({' OR '.join(predicates)}) ORDER BY last_message_at DESC NULLS LAST,kommo_lead_id LIMIT %s""",
        [tenant,*args,PAGE_SIZE])
    raw_rows=cur.fetchall()
    proof=revisions(cur,tenant,'leads',[row['kommo_lead_id'] for row in raw_rows],binding=binding,
        expected_raw={str(row['kommo_lead_id']):row.get('raw') or {} for row in raw_rows}) if raw_rows else {}
    result=[]
    for row in raw_rows:
        ident=str(row['kommo_lead_id'])
        if ident not in proof or not allowed_kommo(policy,row):
            continue
        raw=row.get('raw') if isinstance(row.get('raw'),dict) else {}
        company=raw.get('company_id') or ((raw.get('_embedded') or {}).get('company') or {}).get('id')
        embedded=raw.get('_embedded') if isinstance(raw.get('_embedded'),dict) else {}
        deal_contacts=embedded.get('contacts') or []
        linked_contact=any(isinstance(item,dict) and str(item.get('id') or '') in external_contacts for item in deal_contacts)
        company_match=bool(company_id and str(company)==str(company_id))
        result.append({'id':ident,'title':row.get('name') or '','stage':row.get('stage_name') or '',
            'pipeline':str(row.get('pipeline_id') or ''),'responsible':str(row.get('responsible_user_id') or ''),
            'source':'Kommo','relation':'contact' if linked_contact or not company_match else 'company',
            'source_revision':proof.get(ident)})
    return result


def _tasks(cur, tenant, actor, contact_ids, deal_ids, company_id, route, *, case_id=None):
    from tenant_crm_native_tasks import _profiles, _tenant
    from tenant_native_task_access import read_where, allows
    company=_tenant(cur,tenant)
    profile=_profiles(cur,tenant,company,[actor]).get(int(actor))
    if not profile:
        raise TenantLinearError('Нет доступа к задачам.',403)
    where,args=read_where(profile)
    conditions=[]; related=[]
    if contact_ids:
        conditions.append('t.contact_id=ANY(%s::uuid[])');related.append(contact_ids)
    if deal_ids:
        conditions.append('d.id=ANY(%s::uuid[])');related.append(deal_ids)
    if company_id:
        conditions.append('COALESCE(t.company_id,d.company_id)=%s::uuid');related.append(company_id)
        try:
            contact_profile=current_access(cur,tenant,actor,'customers','view')
            contact_scope,contact_scope_args=scoped_sql(contact_profile,'customers','view','cc')
            conditions.append(f"EXISTS (SELECT 1 FROM saas_crm_native_contacts cc WHERE cc.tenant_id=t.tenant_id              AND (cc.id=t.contact_id OR cc.id=d.contact_id) AND cc.archived_at IS NULL              AND cc.company_id=%s::uuid AND ({contact_scope}))")
            related.extend([company_id,*contact_scope_args])
        except CRMAccessError:
            pass
    if route['provider']=='connect':
        conditions.append('(t.channel_id=%s::uuid AND t.conversation_id=%s)')
        related.extend([route['channel_id'],route['conversation_id']])
    if route['provider']=='kommo':
        conditions.append("(t.origin->>'kind'='dialog' AND t.origin->>'provider'='kommo' AND t.origin->>'lead_id'=%s AND t.origin->>'channel_id'=%s AND t.origin->>'conversation_id'=%s)")
        related.extend([str(route['lead_id']),route['channel_id'],route['conversation_id']])
    if not conditions:return []
    if case_id:
        conditions=["(t.origin->>'kind'='case' AND t.origin->>'id'=%s)"]
        related=[case_id]
    contact_scope,contact_args=_contact_view_scope(cur,tenant,actor,'c')
    cur.execute(f"""SELECT t.id::text AS id,t.text AS title,t.status,t.due_at,t.responsible_id,
          m.display_name AS responsible_name,c.id::text AS contact_id,d.id::text AS deal_id,
          d.title AS deal_title,COALESCE(t.company_id,d.company_id)::text AS company_id,t.created_by,t.tenant_id,
          t.access_responsible_id,d.pipeline_id,d.stage_id,task_owner.department_id AS access_responsible_department_id
        FROM saas_crm_native_tasks t LEFT JOIN saas_crm_native_deals d ON d.tenant_id=t.tenant_id AND d.id=t.deal_id
        LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=t.tenant_id AND c.id=t.contact_id
          AND c.archived_at IS NULL AND ({contact_scope})
        LEFT JOIN saas_tenant_members m ON m.tenant_id=t.tenant_id AND m.telegram_id=t.responsible_id
        LEFT JOIN saas_tenant_members task_owner ON task_owner.tenant_id=t.tenant_id
          AND task_owner.telegram_id=t.access_responsible_id
        WHERE {where} AND ({' OR '.join(conditions)})
        ORDER BY (t.status='open') DESC,t.due_at ASC NULLS LAST,t.created_at DESC LIMIT %s""",
        [*contact_args,*args,*related,PAGE_SIZE])
    result=[]
    from tenant_policy import TenantPolicy
    policy=TenantPolicy(profile)
    for row in cur.fetchall():
        if not allows(policy,row,actor,'view'):
            continue
        row['source']='Beintaskbot'
        row['relation']='company' if company_id and str(row.get('company_id') or '')==str(company_id) and str(row.get('contact_id') or '') not in contact_ids else 'contact'
        result.append(row)
    return result


def _company_dialogs(cur, tenant, policy, company_id, errors=None, *, binding=_BINDING_NOT_READ):
    if not company_id:
        return []
    from tenant_operator_dialogs import projection, runtime_flag
    cur.execute("""SELECT to_regclass('saas_beinsystems_operator_dialog_company_bindings') AS connect,
      to_regclass('public.saas_beinsystems_kommo_dialog_company_bindings') AS kommo,
      to_regclass('saas_crm_native_contact_conversations') AS contact_routes,
      to_regclass('saas_crm_native_dialog_contacts') AS dialog_contacts,
      to_regclass('saas_connect_direct_identities') AS direct_identities,
      to_regclass('saas_connect_identity_conflicts') AS identity_conflicts,
      to_regclass('saas_crm_deals') AS kommo_deals""")
    present=cur.fetchone()
    sources=[];params=[];phone_numbers=[];external_company_ids=[]
    if present.get('connect'):
        sources.append("SELECT 'connect'::text AS provider,0::bigint AS lead_id,b.channel_id::text AS channel_id,b.conversation_id,'company'::text AS relation FROM saas_beinsystems_operator_dialog_company_bindings b WHERE b.tenant_id=%s::uuid AND b.company_id=%s::uuid")
        params.extend([tenant,company_id])
    if present.get('kommo'):
        sources.append("SELECT 'kommo'::text AS provider,b.lead_id,b.channel_id,b.conversation_id,'company'::text AS relation FROM public.saas_beinsystems_kommo_dialog_company_bindings b WHERE b.tenant_id=%s::uuid AND b.company_id=%s::uuid")
        params.extend([tenant,company_id])
    contact_scope,contact_args=_contact_view_scope(cur,tenant,policy.profile.get('telegram_id'),'c')
    if contact_scope != 'FALSE':
        if present.get('contact_routes'):
            sources.append(f"""SELECT 'connect'::text AS provider,conv.lead_id,l.channel_id::text AS channel_id,l.conversation_id,'contact'::text AS relation
              FROM saas_crm_native_contact_conversations l JOIN saas_connect_conversations conv
                ON conv.tenant_id=l.tenant_id AND conv.connect_channel_id=l.channel_id AND conv.conversation_id=l.conversation_id
              JOIN saas_crm_native_contacts c ON c.tenant_id=l.tenant_id AND c.id=l.contact_id AND c.archived_at IS NULL
              WHERE l.tenant_id=%s::uuid AND l.provider='connect' AND c.company_id=%s::uuid AND ({contact_scope})""")
            params.extend([tenant,company_id,*contact_args])
        if present.get('dialog_contacts'):
            sources.append(f"""SELECT m.provider,m.lead_id,m.channel_id,m.conversation_id,'contact'::text AS relation
              FROM saas_crm_native_dialog_contacts m JOIN saas_crm_native_contacts c
                ON c.tenant_id=m.tenant_id AND c.id=m.contact_id AND c.archived_at IS NULL
              WHERE m.tenant_id=%s::uuid AND c.company_id=%s::uuid AND ({contact_scope})""")
            params.extend([tenant,company_id,*contact_args])
        cur.execute(f"""SELECT c.phone FROM saas_crm_native_contacts c
          WHERE c.tenant_id=%s::uuid AND c.company_id=%s::uuid AND c.archived_at IS NULL
            AND ({contact_scope}) AND c.phone<>'' ORDER BY c.id LIMIT 1000""",
          [tenant,company_id,*contact_args])
        for row in cur.fetchall():
            try:phone_numbers.extend(variants(normalize_phone(row.get('phone') or '')))
            except (TypeError,ValueError):pass
        try:
            cur.execute('SAVEPOINT crm_company_record_phone')
            company_scope=current_access(cur,tenant,policy.profile.get('telegram_id'),'companies','view')
            company_where,company_args=scoped_sql(company_scope,'companies','view','co')
            cur.execute(f"""SELECT co.phone FROM saas_crm_native_companies co
              WHERE co.tenant_id=%s::uuid AND co.id=%s::uuid AND co.archived_at IS NULL
                AND ({company_where}) AND co.phone<>''""",[tenant,company_id,*company_args])
            for row in cur.fetchall():
                try:phone_numbers.extend(variants(normalize_phone(row.get('phone') or '')))
                except (TypeError,ValueError):pass
            cur.execute('RELEASE SAVEPOINT crm_company_record_phone')
        except CRMAccessError:
            cur.execute('ROLLBACK TO SAVEPOINT crm_company_record_phone')
            cur.execute('RELEASE SAVEPOINT crm_company_record_phone')
        except Exception:
            cur.execute('ROLLBACK TO SAVEPOINT crm_company_record_phone')
            cur.execute('RELEASE SAVEPOINT crm_company_record_phone')
            if errors is not None:errors.setdefault('Beintaskbot','Источник телефонов компании временно недоступен.')
        try:
            cur.execute('SAVEPOINT crm_company_deal_phones')
            deal_scope=current_access(cur,tenant,policy.profile.get('telegram_id'),'deals','view')
            deal_where,deal_args=scoped_sql(deal_scope,'deals','view','d')
            cur.execute(f"""SELECT d.dialog_phone FROM saas_crm_native_deals d
              WHERE d.tenant_id=%s::uuid AND d.company_id=%s::uuid AND d.archived_at IS NULL
                AND ({deal_where}) AND d.dialog_phone<>'' ORDER BY d.id LIMIT %s""",
              [tenant,company_id,*deal_args,PAGE_SIZE])
            for row in cur.fetchall():
                try:phone_numbers.extend(variants(normalize_phone(row.get('dialog_phone') or '')))
                except (TypeError,ValueError):pass
            cur.execute('RELEASE SAVEPOINT crm_company_deal_phones')
        except CRMAccessError:
            cur.execute('ROLLBACK TO SAVEPOINT crm_company_deal_phones')
            cur.execute('RELEASE SAVEPOINT crm_company_deal_phones')
        except Exception:
            cur.execute('ROLLBACK TO SAVEPOINT crm_company_deal_phones')
            cur.execute('RELEASE SAVEPOINT crm_company_deal_phones')
            if errors is not None:errors.setdefault('Beintaskbot','Источник номеров сделок временно недоступен.')
        phone_numbers=sorted(set(re.sub(r'\D','',value) for value in phone_numbers))
        if phone_numbers and present.get('direct_identities') and present.get('identity_conflicts'):
            conflict_filter="" if not present.get('identity_conflicts') else "AND NOT EXISTS(SELECT 1 FROM saas_connect_identity_conflicts cf WHERE cf.tenant_id=di.tenant_id AND cf.connect_channel_id=di.connect_channel_id AND cf.conversation_id=di.canonical_conversation_id)"
            sources.append(f"""SELECT 'connect'::text AS provider,conv.lead_id,di.connect_channel_id::text AS channel_id,
              di.canonical_conversation_id AS conversation_id,'contact'::text AS relation
              FROM saas_connect_direct_identities di JOIN saas_connect_conversations conv
                ON conv.tenant_id=di.tenant_id AND conv.connect_channel_id=di.connect_channel_id
                  AND conv.conversation_id=di.canonical_conversation_id
              WHERE di.tenant_id=%s::uuid AND split_part(di.identity_key,'@',2) IN ('s.whatsapp.net','c.us')
                AND regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g')=ANY(%s::text[])
                {conflict_filter}""")
            params.extend([tenant,phone_numbers])
    if policy.kommo_access():
        cur.execute('SAVEPOINT crm_company_kommo')
        try:
            from tenant_crm_relation_identity import current_binding
            from tenant_deal_dialog_candidates import allowed_kommo
            from tenant_kommo_board_provenance import revisions
            if binding is _BINDING_NOT_READ:
                binding=current_binding(cur,tenant)
            if binding:
                cur.execute("""SELECT external_id FROM saas_crm_relation_identities
                  WHERE tenant_id=%s::uuid AND provider='kommo' AND entity_type='company'
                    AND account_id=%s AND connection_generation=%s AND internal_id=%s::uuid""",
                  (tenant,binding.account_id,binding.connection_generation,company_id))
                external_company_ids=[str(row['external_id']) for row in cur.fetchall()]
                if external_company_ids:
                    cur.execute("""SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND deleted_at IS NULL
                      AND COALESCE(raw->>'company_id',raw#>>'{_embedded,company,id}',raw#>>'{_embedded,companies,0,id}')=ANY(%s::text[])
                      ORDER BY last_message_at DESC NULLS LAST,kommo_lead_id LIMIT %s""",
                      (tenant,external_company_ids,PAGE_SIZE))
                    raw_deals=[row for row in cur.fetchall() if allowed_kommo(policy,row)]
                    proof=revisions(cur,tenant,'leads',[row['kommo_lead_id'] for row in raw_deals],binding=binding,
                      expected_raw={str(row['kommo_lead_id']):row.get('raw') or {} for row in raw_deals}) if raw_deals else {}
                    lead_ids=[int(row['kommo_lead_id']) for row in raw_deals if str(row['kommo_lead_id']) in proof]
                    if lead_ids:
                        sources.append("SELECT 'kommo'::text AS provider,lead_id,''::text AS channel_id,''::text AS conversation_id,'kommo_company'::text AS relation FROM unnest(%s::bigint[]) AS lead_id")
                        params.append(lead_ids)
            cur.execute('RELEASE SAVEPOINT crm_company_kommo')
        except Exception:
            cur.execute('ROLLBACK TO SAVEPOINT crm_company_kommo')
            cur.execute('RELEASE SAVEPOINT crm_company_kommo')
            if errors is not None:
                errors.setdefault('Kommo','Источник временно недоступен.')
    if not sources:return []
    sql,scopes=projection(cur,policy,allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
    routes=' UNION ALL '.join(sources)
    phone_cte="""route_phones AS (SELECT di.connect_channel_id::text AS channel_id,
      di.canonical_conversation_id AS conversation_id,
      CASE WHEN count(DISTINCT regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g'))=1
        THEN '+'||min(regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g')) ELSE '' END AS phone
      FROM company_routes cr JOIN saas_connect_direct_identities di
        ON cr.provider='connect' AND cr.channel_id=di.connect_channel_id::text
          AND cr.conversation_id=di.canonical_conversation_id
      WHERE di.tenant_id=%s::uuid AND split_part(di.identity_key,'@',2) IN ('s.whatsapp.net','c.us')
        AND NOT EXISTS(SELECT 1 FROM saas_connect_identity_conflicts cf
          WHERE cf.tenant_id=di.tenant_id AND cf.connect_channel_id=di.connect_channel_id
            AND cf.conversation_id=di.canonical_conversation_id)
      GROUP BY di.connect_channel_id,di.canonical_conversation_id)"""
    if present.get('direct_identities') and present.get('identity_conflicts'):
        phones_sql=phone_cte;phone_args=[tenant]
    else:
        phones_sql="route_phones AS (SELECT ''::text AS channel_id,''::text AS conversation_id,''::text AS phone WHERE FALSE)";phone_args=[]
    dialog_contact_join=(f"""LEFT JOIN saas_crm_native_dialog_contacts dc ON dc.tenant_id=%s::uuid
          AND dc.provider=v.provider AND dc.lead_id=v.lead_id AND dc.channel_id=v.channel_id
          AND dc.conversation_id=v.conversation_id
          AND EXISTS (SELECT 1 FROM saas_crm_native_contacts c WHERE c.tenant_id=dc.tenant_id
            AND c.id=dc.contact_id AND c.archived_at IS NULL AND ({contact_scope}))"""
          if present.get('dialog_contacts') else '')
    contact_conversation_join=(f"""LEFT JOIN saas_crm_native_contact_conversations cc ON v.provider='connect'
          AND cc.tenant_id=%s::uuid AND cc.provider='connect' AND cc.channel_id::text=v.channel_id
          AND cc.conversation_id=v.conversation_id
        LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=cc.tenant_id
          AND c.id=cc.contact_id AND c.archived_at IS NULL AND ({contact_scope})"""
          if present.get('contact_routes') else '')
    kommo_join=("""LEFT JOIN saas_crm_deals k ON v.provider='kommo' AND k.tenant_id=%s::uuid
          AND k.kommo_lead_id=v.lead_id AND k.deleted_at IS NULL""" if present.get('kommo_deals') else '')
    dialog_contact_args=[tenant,*contact_args] if present.get('dialog_contacts') else []
    contact_route_args=[tenant,*contact_args] if present.get('contact_routes') else []
    kommo_join_args=[tenant] if present.get('kommo_deals') else []
    relation_join="""(cr.provider='kommo' AND cr.relation='kommo_company' AND cr.lead_id=v.lead_id) OR
      (cr.provider=v.provider AND cr.relation<>'kommo_company' AND cr.channel_id=v.channel_id
        AND cr.conversation_id=v.conversation_id AND (cr.provider='connect' OR cr.lead_id=v.lead_id))"""
    connect_phone_parts=['rp.phone']
    if present.get('dialog_contacts'):
        connect_phone_parts.insert(0,'dc.customer_phone')
    if present.get('contact_routes'):
        connect_phone_parts.append('c.phone')
    connect_phone='COALESCE('+','.join(connect_phone_parts)+",'')"
    kommo_phone="COALESCE(k.phone,'')" if present.get('kommo_deals') else "''::text"
    cur.execute(sql+f""", company_routes AS ({routes}), {phones_sql}
        SELECT DISTINCT ON (v.provider,v.lead_id,v.channel_id,v.conversation_id)
          v.provider,v.lead_id,v.channel_id,v.conversation_id,v.customer_name,v.channel_name,
          v.assigned_to,v.assignee_name,
          CASE WHEN v.provider='connect' THEN {connect_phone}
            ELSE {kommo_phone} END AS customer_phone,
          'company'::text AS relation
        FROM visible v JOIN company_routes cr ON {relation_join}
        LEFT JOIN route_phones rp ON v.provider='connect' AND rp.channel_id=v.channel_id AND rp.conversation_id=v.conversation_id
        {dialog_contact_join}
        {contact_conversation_join}
        {kommo_join}
        ORDER BY v.provider,v.lead_id,v.channel_id,v.conversation_id,
          CASE cr.relation WHEN 'direct' THEN 3 WHEN 'contact' THEN 2 ELSE 1 END DESC
        LIMIT %s""",
        (tenant,tenant,*scopes,runtime_flag('AI_AGENTS_ENABLED'),*params,*phone_args,
         *dialog_contact_args,*contact_route_args,*kommo_join_args,PAGE_SIZE))
    return [dict(row) for row in cur.fetchall()]


def read(profile, data):
    """Read CRM records only for the exact visible dialogue that opened CRM."""
    with _connect() as conn, conn.cursor() as cur:
        tenant,actor,policy,route=_route(cur,profile,data)
        case_id = data.get('case_id')
        if case_id:
            from tenant_native_task_context import _case_route
            origin=_case_route(cur,profile,case_id,'view')
            if any(str(origin[key])!=str(route[key]) for key in ('provider','lead_id','channel_id','conversation_id')):
                raise TenantLinearError('case_unavailable',404)
        company_binding=_dialog_company(cur,tenant,actor,policy,route)
        company_id=str(company_binding.get('company_id') or '')
        saved_record=_saved_dialog_contact(cur,tenant,route)
        saved_conflict=bool(saved_record and saved_record.get('conflict'))
        saved=None
        lookup_phone=data.get('lookup_phone')
        number=lookup_phone or _verified_phone(cur,tenant,route)
        fallback_phone=_phone_digits(number)
        canonical,numbers=fallback_phone
        if lookup_phone and not canonical:
            raise TenantLinearError('Введите полный номер телефона.')
        contacts=[]
        contact_error=''
        try:
            cur.execute('SAVEPOINT crm_contact_lookup')
            contact_profile=current_access(cur,tenant,actor,'customers','view')
            if saved_record and not saved_conflict:
                saved=_visible_saved_contact(cur,tenant,contact_profile,saved_record)
                if saved and not lookup_phone and saved_record['customer_phone']:
                    canonical,numbers=_phone_digits(saved_record['customer_phone'])
            contacts=_contact_rows(cur,tenant,contact_profile,numbers,company_id=company_id or None)
            cur.execute('RELEASE SAVEPOINT crm_contact_lookup')
        except CRMAccessError:
            contact_error='Нет доступа к контактам.'
            cur.execute('ROLLBACK TO SAVEPOINT crm_contact_lookup')
            cur.execute('RELEASE SAVEPOINT crm_contact_lookup')
        except Exception:
            saved=None
            canonical,numbers=fallback_phone
            contact_error='Источник контактов временно недоступен.'
            cur.execute('ROLLBACK TO SAVEPOINT crm_contact_lookup')
            cur.execute('RELEASE SAVEPOINT crm_contact_lookup')
        if saved:
            contacts=[row for row in contacts if row['id']!=saved['id']]
            contacts.insert(0,{**saved,'source':'Beintaskbot','selected':True})
        contact_can_edit=bool(not route['owner_overview_read_only'] and policy.allows_action('dialogs','update') and not contact_error
                              and (not saved_record or saved or saved_conflict))
        if not saved and canonical:
            exact=[row for row in contacts if _phone_digits(row.get('phone'))[0]==canonical]
            if len(exact)==1:
                contacts=exact+[row for row in contacts if row not in exact]
        exact_contacts=[row for row in contacts if canonical and _phone_digits(row.get('phone'))[0]==canonical]
        inferred_company_ids={str(row['company_id']) for row in exact_contacts if row.get('company_id')}
        if company_id and not data.get('lookup_phone'):
            inferred_company_ids.add(company_id)
        if numbers:
            try:
                cur.execute('SAVEPOINT crm_company_phone_lookup')
                company_profile=current_access(cur,tenant,actor,'companies','view')
                company_where,company_args=scoped_sql(company_profile,'companies','view','co')
                cur.execute(f"""SELECT co.id::text AS id FROM saas_crm_native_companies co
                  WHERE co.tenant_id=%s::uuid AND co.archived_at IS NULL AND ({company_where})
                    AND regexp_replace(co.phone,'[^0-9]','','g')=ANY(%s::text[]) LIMIT %s""",
                  [tenant,*company_args,numbers,PAGE_SIZE])
                inferred_company_ids.update(str(row['id']) for row in cur.fetchall())
                cur.execute('RELEASE SAVEPOINT crm_company_phone_lookup')
            except CRMAccessError:
                cur.execute('ROLLBACK TO SAVEPOINT crm_company_phone_lookup')
                cur.execute('RELEASE SAVEPOINT crm_company_phone_lookup')
            except Exception:
                cur.execute('ROLLBACK TO SAVEPOINT crm_company_phone_lookup')
                cur.execute('RELEASE SAVEPOINT crm_company_phone_lookup')
            try:
                cur.execute('SAVEPOINT crm_deal_phone_lookup')
                deal_profile_for_phone=current_access(cur,tenant,actor,'deals','view')
                deal_where,deal_args=scoped_sql(deal_profile_for_phone,'deals','view','d')
                cur.execute(f"""SELECT DISTINCT d.company_id::text AS id FROM saas_crm_native_deals d
                  WHERE d.tenant_id=%s::uuid AND d.archived_at IS NULL AND d.company_id IS NOT NULL
                    AND ({deal_where}) AND regexp_replace(d.dialog_phone,'[^0-9]','','g')=ANY(%s::text[]) LIMIT %s""",
                  [tenant,*deal_args,numbers,PAGE_SIZE])
                inferred_company_ids.update(str(row['id']) for row in cur.fetchall())
                cur.execute('RELEASE SAVEPOINT crm_deal_phone_lookup')
            except CRMAccessError:
                cur.execute('ROLLBACK TO SAVEPOINT crm_deal_phone_lookup')
                cur.execute('RELEASE SAVEPOINT crm_deal_phone_lookup')
            except Exception:
                cur.execute('ROLLBACK TO SAVEPOINT crm_deal_phone_lookup')
                cur.execute('RELEASE SAVEPOINT crm_deal_phone_lookup')
        company_conflict=len(inferred_company_ids)>1
        effective_company=next(iter(inferred_company_ids)) if len(inferred_company_ids)==1 else ''
        company_candidates=_company_candidates(cur,tenant,actor,inferred_company_ids) if numbers else []
        if data.get('lookup_phone'):
            return {'contacts':contacts[:PAGE_SIZE],'matching_contacts':exact_contacts[:PAGE_SIZE],
                'deals':[],'tasks':[],'dialogs':[],'phone':canonical,'company':{'id':'','name':''},
                'company_candidates':company_candidates,'company_conflict':company_conflict,
                'contact_conflict':saved_conflict or (len(exact_contacts)>1 and not saved),
                'contact_binding':bool(saved),'contact_can_edit':contact_can_edit,
                'contact_error':contact_error,'source_errors':{}}
        effective_contact_ids=[str(row['id']) for row in exact_contacts]
        if saved:
            effective_contact_ids=[str(saved['id'])]
        deal_rows=[];errors={}
        try:
            cur.execute('SAVEPOINT crm_native_deals')
            deal_profile=current_access(cur,tenant,actor,'deals','view')
            deal_rows=_native_deals(cur,tenant,deal_profile,effective_contact_ids,numbers,effective_company or None,route)
            cur.execute('RELEASE SAVEPOINT crm_native_deals')
        except CRMAccessError:
            errors['Beintaskbot']='Нет доступа к сделкам Beintaskbot.'
            cur.execute('ROLLBACK TO SAVEPOINT crm_native_deals')
            cur.execute('RELEASE SAVEPOINT crm_native_deals')
        except Exception:
            errors['Beintaskbot']='Источник Beintaskbot временно недоступен.'
            cur.execute('ROLLBACK TO SAVEPOINT crm_native_deals')
            cur.execute('RELEASE SAVEPOINT crm_native_deals')
        kommo_rows=_optional(cur,'crm_kommo_deals','Kommo',
            lambda:_kommo_deals(cur,tenant,policy,effective_contact_ids,effective_company or None,numbers),errors)
        deal_rows.extend(kommo_rows)
        native_ids=[str(row['id']) for row in deal_rows if row.get('source')=='Beintaskbot']
        tasks=[]
        tasks=_optional(cur,'crm_internal_tasks','Задачи Beintaskbot',
            lambda:_tasks(cur,tenant,actor,effective_contact_ids,native_ids,effective_company or None,route,case_id=case_id),errors)
        dialogs=_optional(cur,'crm_company_dialogs','Диалоги компании',
            lambda:_company_dialogs(cur,tenant,policy,effective_company,errors),errors)
        return {'contacts':contacts[:PAGE_SIZE],'matching_contacts':exact_contacts[:PAGE_SIZE],
            'deals':deal_rows[:PAGE_SIZE],'tasks':tasks[:PAGE_SIZE],
            'dialogs':dialogs[:PAGE_SIZE], 'phone':canonical,'company':{'id':effective_company,
            'name':company_binding.get('company_name') or next((row.get('company_name') for row in contacts if row.get('company_id')==effective_company),'')},
            'company_candidates':company_candidates,
            'company_conflict':company_conflict,'contact_conflict':saved_conflict or (len(exact_contacts)>1 and not saved),
            'contact_binding':bool(saved),'contact_can_edit':contact_can_edit,
            'contact_error':contact_error,'source_errors':errors}


def save_contact(profile, data):
    """Explicitly attach a chosen or newly-created contact to a visible route."""
    from tenant_crm_native_contacts import _fields as contact_fields, _valid_id
    from tenant_crm_native_access import authorize_create
    from tenant_dialog_company_binding import read_dialogue_binding
    canonical,numbers=_phone_digits(data.get('phone'))
    if not canonical:
        raise TenantLinearError('Введите полный номер телефона.')
    with _connect() as conn:
        with conn.cursor() as cur:
            tenant,actor,policy,route=_route(cur,profile,data,action='update')
            company_binding=read_dialogue_binding(cur,tenant,actor,policy,route) or {}
            existing=_saved_dialog_contact(cur,tenant,route)
            try:
                view_profile=current_access(cur,tenant,actor,'customers','view')
            except CRMAccessError:
                raise TenantLinearError('Нет доступа к контактам.',403) from None
            existing_id=''
            if existing and existing.get('conflict'):
                raise TenantLinearError('Для диалога сохранены противоречивые связи контакта. Сначала разрешите конфликт в карточке контакта.',409)
            if existing:
                existing_id=str(existing['contact_id'])
                row=locked_resource(cur,view_profile,'customers','view',
                    'saas_crm_native_contacts',tenant,existing_id)
                if not row:
                    raise TenantLinearError('Контакт недоступен.',403)
                if str(existing['contact_id'])!=str(data.get('contact_id') or ''):
                    raise TenantLinearError('У диалога уже есть привязанный контакт. Сначала проверьте существующую связь.',409)
                if _phone_digits(existing['customer_phone'])[0]!=canonical:
                    raise TenantLinearError('Номер клиента в привязке изменился.',409)
            ident=data.get('contact_id')
            created=False
            if existing_id:
                ident=existing_id
            elif ident:
                ident=_valid_id(ident)
                row=locked_resource(cur,view_profile,'customers','view',
                    'saas_crm_native_contacts',tenant,ident)
                if not row or _phone_digits(row.get('phone'))[0]!=canonical:
                    raise TenantLinearError('Выберите контакт с точно совпадающим полным номером.',409)
            else:
                name=str(data.get('name') or '').strip()
                if not name or len(name)>180:
                    raise TenantLinearError('Укажите имя нового контакта.')
                create_profile=current_access(cur,tenant,actor,'customers','create')
                authorize_create(cur,create_profile,'customers',tenant,actor)
                cur.execute("""SELECT id FROM saas_crm_native_contacts WHERE tenant_id=%s::uuid
                  AND archived_at IS NULL AND regexp_replace(phone,'[^0-9]','','g')=ANY(%s::text[]) LIMIT 2""",
                  (tenant,numbers))
                if cur.fetchall():
                    raise TenantLinearError('По этому номеру уже есть контакт. Выберите его из списка.',409)
                ident=str(uuid.uuid4())
                name,phone,email=contact_fields(name,canonical,'')
                cur.execute("""INSERT INTO saas_crm_native_contacts(id,tenant_id,display_name,phone,access_responsible_id)
                  VALUES(%s::uuid,%s::uuid,%s,%s,%s)""",(ident,tenant,name,phone,actor))
                created=True
                row={'company_id':None}
            # A company selected in the existing Company pane is authoritative.
            # Preserve any prior contact-company link and report a conflict.
            binding_company=str(company_binding.get('company_id') or '')
            explicit_company=str(data.get('company_id') or '')
            if binding_company and explicit_company and explicit_company!=binding_company:
                raise TenantLinearError('У диалога уже выбрана другая компания. Проверьте связь.',409)
            requested_company=binding_company or explicit_company
            if requested_company:
                assigned=str(row.get('company_id') or '')
                if assigned and assigned!=requested_company:
                    raise TenantLinearError('У контакта уже привязана другая компания. Связь сохранена.',409)
                if not assigned:
                    try:
                        update_profile=current_access(cur,tenant,actor,'customers','update')
                    except CRMAccessError:
                        raise TenantLinearError('Нет права изменить компанию этого контакта.',403) from None
                    if not locked_resource(cur,update_profile,'customers','update',
                            'saas_crm_native_contacts',tenant,ident):
                        raise TenantLinearError('Нет права изменить компанию этого контакта.',403)
                    if not locked_resource(cur,current_access(cur,tenant,actor,'companies','view'),'companies','view',
                            'saas_crm_native_companies',tenant,requested_company):
                        raise TenantLinearError('Компания недоступна.',404)
                    from tenant_crm_native_access import require_local_relation
                    require_local_relation(cur,tenant,'contact')
                    cur.execute("UPDATE saas_crm_native_contacts SET company_id=%s::uuid,updated_at=now() WHERE tenant_id=%s::uuid AND id=%s::uuid",
                        (requested_company,tenant,ident))
            cur.execute("""INSERT INTO saas_crm_native_dialog_contacts
                (tenant_id,provider,lead_id,channel_id,conversation_id,contact_id,customer_phone,created_by)
                VALUES(%s::uuid,%s,%s,%s,%s,%s::uuid,%s,%s)
                ON CONFLICT(tenant_id,provider,lead_id,channel_id,conversation_id) DO NOTHING""",
                (tenant,route['provider'],route['lead_id'],route['channel_id'],route['conversation_id'],ident,canonical,actor))
            cur.execute("""SELECT contact_id::text AS contact_id,customer_phone FROM saas_crm_native_dialog_contacts
              WHERE tenant_id=%s::uuid AND provider=%s AND lead_id=%s AND channel_id=%s AND conversation_id=%s""",
              (tenant,route['provider'],route['lead_id'],route['channel_id'],route['conversation_id']))
            linked=cur.fetchone()
            if not linked or str(linked['contact_id'])!=str(ident) or _phone_digits(linked['customer_phone'])[0]!=canonical:
                raise TenantLinearError('В диалоге уже сохранена другая связь. Обновите экран.',409)
            if route['provider']=='connect':
                from tenant_connect_direct_identity import direct_identity
                from tenant_connect_identity import conflicted
                if direct_identity(route['conversation_id']) and not conflicted(cur,tenant,route['channel_id'],route['conversation_id']):
                    cur.execute("""SELECT contact_id::text AS contact_id FROM saas_crm_native_contact_conversations
                      WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s::uuid
                        AND conversation_id=%s FOR UPDATE""",(tenant,route['channel_id'],route['conversation_id']))
                    legacy=cur.fetchone()
                    if legacy and str(legacy['contact_id'])!=str(ident):
                        raise TenantLinearError('Для диалога уже сохранён другой контакт. Связь сохранена.',409)
                    cur.execute("""INSERT INTO saas_crm_native_contact_conversations
                      (tenant_id,provider,channel_id,conversation_id,contact_id)
                      VALUES(%s::uuid,'connect',%s::uuid,%s,%s::uuid)
                      ON CONFLICT(tenant_id,provider,channel_id,conversation_id) DO NOTHING""",
                      (tenant,route['channel_id'],route['conversation_id'],ident))
                    cur.execute("""SELECT contact_id::text AS contact_id FROM saas_crm_native_contact_conversations
                      WHERE tenant_id=%s::uuid AND provider='connect' AND channel_id=%s::uuid AND conversation_id=%s""",
                      (tenant,route['channel_id'],route['conversation_id']))
                    legacy=cur.fetchone()
                    if not legacy or str(legacy['contact_id'])!=str(ident):
                        raise TenantLinearError('Для диалога уже сохранён другой контакт. Связь сохранена.',409)
        conn.commit()
        return {'contact_id':str(ident),'phone':canonical,'created':created,'company_id':requested_company or None,
            'already_linked':bool(existing_id)}


def related_dialogs_for_deal(cur, tenant, policy, source, deal, *, binding=None, source_errors=None):
    """Enrich a deal already authorized on this cursor, without opening a transaction."""
    from tenant_crm_relation_identity import current_binding, lock_read_binding
    from tenant_kommo_board_provenance import revisions
    from tenant_operator_dialogs import projection, runtime_flag

    actor = policy.profile['telegram_id']
    contact_ids = []
    company_id = ''
    channel = conversation = None
    if source == 'native':
        if deal.get('contact_id'):
            contact_ids = [str(deal['contact_id'])]
        company_id = str(deal.get('company_id') or '')
        # The recorded source phone is not a client link. It can survive
        # detachment or originate from another operator's dialogue. Keep
        # exact saved routes, but expand by phone only for the visible client.
        number = ''
        channel, conversation = deal.get('channel_id'), deal.get('conversation_id')
        if company_id and policy.kommo_access():
            binding = lock_read_binding(cur, tenant)
    else:
        raw = deal.get('raw') if isinstance(deal.get('raw'), dict) else {}
        embedded = raw.get('_embedded') if isinstance(raw.get('_embedded'), dict) else {}
        company = embedded.get('company') if isinstance(embedded.get('company'), dict) else {}
        external_company = str(company.get('id') or raw.get('company_id') or '')
        if external_company:
            cur.execute("""SELECT internal_id::text AS internal_id FROM saas_crm_relation_identities
                WHERE tenant_id=%s::uuid AND provider='kommo' AND entity_type='company'
                  AND account_id=%s AND connection_generation=%s AND external_id=%s""",
                (tenant, binding.account_id, binding.connection_generation, external_company))
            mapped = cur.fetchone()
            company_id = str((mapped or {}).get('internal_id') or '')
        number = deal.get('phone') or ''
        contacts = embedded.get('contacts') or []
        external_ids = [str(item['id']) for item in contacts if isinstance(item, dict) and item.get('id')]
        if external_ids:
            cur.execute("""SELECT internal_id::text FROM saas_crm_relation_identities
                WHERE tenant_id=%s::uuid AND provider='kommo' AND entity_type='contact'
                  AND account_id=%s AND connection_generation=%s AND external_id=ANY(%s::text[])""",
                (tenant, binding.account_id, binding.connection_generation, external_ids))
            contact_ids = [row['internal_id'] for row in cur.fetchall()]
    canonical_override=False
    if source=='kommo' and binding:
        from tenant_kommo_local_state import read as read_local
        overlay=read_local(cur,binding,'leads',str(deal['kommo_lead_id'])) or {}
        linked=overlay.get('deal_fields') or {}
        if 'contact_id' in linked:
            canonical_override=True
            contact_ids=[linked['contact_id']] if linked['contact_id'] else []
            # A manually linked CRM customer supersedes inherited provider
            # associations. Do not look up unrelated history by an old phone.
            number=''
            company_id=''
    contact_scope,contact_args=_contact_view_scope(cur,tenant,actor,'c')
    if contact_ids:
        cur.execute(f"""SELECT c.id::text AS id,c.phone FROM saas_crm_native_contacts c
          WHERE c.tenant_id=%s::uuid AND c.id=ANY(%s::uuid[])
            AND c.archived_at IS NULL AND ({contact_scope})""",
          [tenant,contact_ids,*contact_args])
        visible_contacts=cur.fetchall()
        contact_ids=[row['id'] for row in visible_contacts]
        if (source=='native' or canonical_override) and not number and visible_contacts:
            number=visible_contacts[0]['phone']
    canonical,numbers=_phone_digits(number)
    predicates=[];params=[]
    cur.execute("""SELECT to_regclass('saas_beinsystems_operator_dialog_company_bindings') AS connect,
      to_regclass('public.saas_beinsystems_kommo_dialog_company_bindings') AS kommo""")
    company_tables=cur.fetchone()
    company_predicates=[];company_params=[]
    if company_id and company_tables.get('connect'):
        company_predicates.append("EXISTS(SELECT 1 FROM saas_beinsystems_operator_dialog_company_bindings cb WHERE cb.tenant_id=%s::uuid AND cb.channel_id::text=v.channel_id AND cb.conversation_id=v.conversation_id AND cb.company_id=%s::uuid)")
        company_params.extend([tenant,company_id])
    if company_id and company_tables.get('kommo'):
        company_predicates.append("EXISTS(SELECT 1 FROM public.saas_beinsystems_kommo_dialog_company_bindings cb WHERE cb.tenant_id=%s::uuid AND cb.lead_id=v.lead_id AND cb.channel_id=v.channel_id AND cb.conversation_id=v.conversation_id AND cb.company_id=%s::uuid)")
        company_params.extend([tenant,company_id])
    if company_predicates:
        predicates.extend(company_predicates);params.extend(company_params)
    if contact_ids:
        predicates.append("EXISTS(SELECT 1 FROM saas_crm_native_dialog_contacts dc WHERE dc.tenant_id=%s::uuid AND dc.provider=v.provider AND dc.lead_id=v.lead_id AND dc.channel_id=v.channel_id AND dc.conversation_id=v.conversation_id AND dc.contact_id=ANY(%s::uuid[]))")
        params.extend([tenant,contact_ids])
        predicates.append("EXISTS(SELECT 1 FROM saas_crm_native_contact_conversations cc WHERE cc.tenant_id=%s::uuid AND cc.provider='connect' AND cc.channel_id::text=v.channel_id AND cc.conversation_id=v.conversation_id AND cc.contact_id=ANY(%s::uuid[]))")
        params.extend([tenant,contact_ids])
    if numbers:
        predicates.append("regexp_replace(dc.customer_phone,'[^0-9]','','g')=ANY(%s::text[])")
        params.append(numbers)
        predicates.append("EXISTS(SELECT 1 FROM saas_connect_direct_identities di WHERE v.provider='connect' AND di.tenant_id=%s::uuid AND di.connect_channel_id::text=v.channel_id AND di.canonical_conversation_id=v.conversation_id AND split_part(di.identity_key,'@',2) IN ('s.whatsapp.net','c.us') AND regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g')=ANY(%s::text[]) AND NOT EXISTS(SELECT 1 FROM saas_connect_identity_conflicts cf WHERE cf.tenant_id=di.tenant_id AND cf.connect_channel_id=di.connect_channel_id AND cf.conversation_id=di.canonical_conversation_id))")
        params.extend([tenant,numbers])
    if channel and conversation:
        predicates.append('(v.provider=\'connect\' AND v.channel_id=%s AND v.conversation_id=%s)')
        params.extend([str(channel),conversation])
    if not predicates:return []
    sql,scopes=projection(cur,policy,allow_closed_archive=True,owner_overview=policy.profile.get('role')=='owner')
    cur.execute(sql+f""", route_phones AS (
        SELECT di.connect_channel_id::text AS channel_id,di.canonical_conversation_id AS conversation_id,
          CASE WHEN count(DISTINCT regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g'))=1
            THEN '+'||min(regexp_replace(split_part(di.identity_key,'@',1),'[^0-9]','','g')) ELSE '' END AS phone
        FROM saas_connect_direct_identities di WHERE di.tenant_id=%s::uuid
          AND split_part(di.identity_key,'@',2) IN ('s.whatsapp.net','c.us')
          AND NOT EXISTS(SELECT 1 FROM saas_connect_identity_conflicts cf
            WHERE cf.tenant_id=di.tenant_id AND cf.connect_channel_id=di.connect_channel_id
              AND cf.conversation_id=di.canonical_conversation_id)
        GROUP BY di.connect_channel_id,di.canonical_conversation_id
      )
      SELECT v.provider,v.lead_id,v.channel_id,v.conversation_id,v.customer_name,v.channel_name,
        v.assigned_to,v.assignee_name,
        CASE WHEN v.provider='connect' THEN COALESCE(dc.customer_phone,rp.phone,c.phone,'')
          ELSE COALESCE(k.phone,'') END AS customer_phone
      FROM visible v
      LEFT JOIN route_phones rp ON v.provider='connect' AND rp.channel_id=v.channel_id AND rp.conversation_id=v.conversation_id
      LEFT JOIN saas_crm_deals k ON v.provider='kommo' AND k.tenant_id=%s::uuid
        AND k.kommo_lead_id=v.lead_id AND k.deleted_at IS NULL
      LEFT JOIN saas_crm_native_dialog_contacts dc ON dc.tenant_id=%s::uuid
        AND dc.provider=v.provider AND dc.lead_id=v.lead_id AND dc.channel_id=v.channel_id
        AND dc.conversation_id=v.conversation_id
        AND EXISTS (SELECT 1 FROM saas_crm_native_contacts c WHERE c.tenant_id=dc.tenant_id
          AND c.id=dc.contact_id AND c.archived_at IS NULL AND ({contact_scope}))
      LEFT JOIN saas_crm_native_contact_conversations cc ON v.provider='connect'
        AND cc.tenant_id=%s::uuid AND cc.provider='connect' AND cc.channel_id::text=v.channel_id
        AND cc.conversation_id=v.conversation_id
      LEFT JOIN saas_crm_native_contacts c ON c.tenant_id=cc.tenant_id
        AND c.id=cc.contact_id AND c.archived_at IS NULL AND ({contact_scope})
      WHERE ({' OR '.join(predicates)}) ORDER BY v.channel_name,v.conversation_id LIMIT %s""",
      (tenant,tenant,*scopes,runtime_flag('AI_AGENTS_ENABLED'),tenant,tenant,
       tenant,*contact_args,tenant,*contact_args,*params,PAGE_SIZE))
    rows=[dict(row) for row in cur.fetchall()]
    result=[]
    contact_keys=set()
    if contact_ids:
        cur.execute("""SELECT provider,lead_id::text AS lead_id,channel_id,conversation_id
          FROM saas_crm_native_dialog_contacts WHERE tenant_id=%s::uuid AND contact_id=ANY(%s::uuid[])""",
          (tenant,contact_ids))
        contact_keys.update((row['provider'],str(row['lead_id']),str(row['channel_id']),row['conversation_id']) for row in cur.fetchall())
        cur.execute("""SELECT 'connect'::text AS provider,conv.lead_id::text AS lead_id,
            cc.channel_id::text AS channel_id,cc.conversation_id
          FROM saas_crm_native_contact_conversations cc JOIN saas_connect_conversations conv
            ON conv.tenant_id=cc.tenant_id AND conv.connect_channel_id=cc.channel_id AND conv.conversation_id=cc.conversation_id
          WHERE cc.tenant_id=%s::uuid AND cc.provider='connect' AND cc.contact_id=ANY(%s::uuid[])""",
          (tenant,contact_ids))
        contact_keys.update((row['provider'],str(row['lead_id']),str(row['channel_id']),row['conversation_id']) for row in cur.fetchall())
    company_rows=[]
    if company_id:
        cur.execute('SAVEPOINT crm_deal_company_dialogs')
        try:
            company_rows=_company_dialogs(cur,tenant,policy,company_id,source_errors,binding=binding)
            cur.execute('RELEASE SAVEPOINT crm_deal_company_dialogs')
        except Exception:
            cur.execute('ROLLBACK TO SAVEPOINT crm_deal_company_dialogs')
            cur.execute('RELEASE SAVEPOINT crm_deal_company_dialogs')
            if source_errors is not None:
                source_errors.setdefault('Beintaskbot','Источник диалогов Beintaskbot временно недоступен.')
    by_key={}
    company_keys={(row['provider'],str(row['lead_id']),str(row['channel_id']),row['conversation_id'])
                  for row in company_rows}
    for row in [*rows,*company_rows]:
        key=(row['provider'],str(row['lead_id']),str(row['channel_id']),row['conversation_id'])
        direct=bool(source=='native' and channel and str(channel)==str(row['channel_id']) and conversation==row['conversation_id'])
        same_contact=key in contact_keys or bool(canonical and _phone_digits(row.get('customer_phone'))[0]==canonical)
        same_company=key in company_keys
        relation='direct' if direct else 'contact' if same_contact else 'company' if same_company else 'contact'
        rank={'direct':3,'contact':2,'company':1}[relation]
        previous=by_key.get(key)
        if not previous or rank>previous[0]:by_key[key]=(rank,{**row,'relation':relation})
    result=[item[1] for item in by_key.values()]
    # The cached Kommo snapshots are authorized independently of route visibility.
    kommo_ids=sorted({int(row['lead_id']) for row in result if row['provider']=='kommo'})
    if kommo_ids:
        if source == 'native' and not company_id:
            binding = lock_read_binding(cur, tenant)
        if not binding:
            result=[row for row in result if row['provider']!='kommo']
        else:
            cur.execute("""SELECT * FROM saas_crm_deals WHERE tenant_id=%s::uuid AND deleted_at IS NULL
              AND kommo_lead_id=ANY(%s::bigint[])""",(tenant,kommo_ids))
            kommo_deals=[row for row in cur.fetchall() if policy.can_access_kommo_deal(row)]
            proof=revisions(cur,tenant,'leads',[row['kommo_lead_id'] for row in kommo_deals],binding=binding,
              expected_raw={str(row['kommo_lead_id']):row.get('raw') or {} for row in kommo_deals}) if kommo_deals else {}
            # The Kommo caller rechecks its binding after all optional reads.
            # Native deals can also show Kommo chats; recheck those here.
            if source == 'native' and binding != current_binding(cur, tenant, lock=False):
                proof = {}
            result=[row for row in result if row['provider']!='kommo' or str(row['lead_id']) in proof]
    return result[:PAGE_SIZE]
