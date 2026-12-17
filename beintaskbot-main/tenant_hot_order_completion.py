"""Completion, review and snapshotted rewards in one local transaction."""
import hashlib
import json
import uuid
from datetime import datetime

from tenant_platform import _connect
from tenant_hot_orders import identity,public_row,TenantHotOrderError,visible_order_reward
from tenant_hot_order_schema import ensure_hot_order_schema
from tenant_hot_order_completion_schema import enqueue_completion_notice
from tenant_hot_order_rewards import accrue_installation_reward, accrue_reward
from tenant_hot_order_reward_policy import combined_reward_minor, installation_amount


def completion_command(profile: dict, data: dict) -> dict:
    action = data.get('action')
    if action not in {'complete','approve','reject'}:
        raise TenantHotOrderError('Əməliyyat düzgün deyil.')
    order_id,request_id = identity(data.get('order_id')),identity(data.get('request_id'))
    text = data.get('result_text' if action=='complete' else 'reason','')
    if not isinstance(text,str) or len(text.strip())>8000 or (action in {'complete','reject'} and not text.strip()):
        raise TenantHotOrderError('Nəticə və ya imtina səbəbini yazın.')
    text = text.strip()
    try:
        version = datetime.fromisoformat(str(data.get('expected_updated_at') or ''))
        if version.tzinfo is None:
            raise ValueError()
    except ValueError:
        raise TenantHotOrderError('Sifarişin versiyası düzgün deyil.') from None
    payload = {'order_id':order_id,'action':action,'text':text,'version':version.isoformat()}
    priced = 'installation_amount' in data or 'project_manager_id' in data
    amount, manager = None, None
    if priced:
        if action != 'approve' or not {'installation_amount','project_manager_id'} <= set(data):
            raise TenantHotOrderError('Montaj məbləği və layihə meneceri birlikdə tələb olunur.')
        from tenant_hot_order_card import responsible_id
        amount, manager = installation_amount(data['installation_amount']), responsible_id(data['project_manager_id'])
        if manager is None:
            raise TenantHotOrderError('Layihə menecerini seçin.')
        payload.update(installation_paid_minor=amount,project_manager_id=manager)
    fingerprint = hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()
    tenant,user = str(profile['tenant_id']),int(profile['telegram_id'])
    from tenant_order_deal_links import current

    with _connect() as conn:
        ensure_hot_order_schema(conn)
        with conn.cursor() as cur:
            fresh, policy = current(cur, profile, action='update')
            # Actor/request lock prevents reuse across two different orders.
            cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',('hot-command:'+tenant+':'+str(user)+':'+request_id,))
            cur.execute('SELECT * FROM saas_hot_orders WHERE tenant_id=%s::uuid AND id=%s::uuid FOR UPDATE',(tenant,order_id))
            row = cur.fetchone()
            if not row or not policy.owns_tenant(row):
                raise TenantHotOrderError('Sifariş tapılmadı.',404)
            piecework = row.get('installation_rates') is not None
            pending_installation = piecework and row.get('installation_approved_at') is None
            owner_review = policy.requires_owner_for(row)
            if piecework and not policy.allowed('view'):
                raise TenantHotOrderError('İcazə yoxdur.',403)
            if action=='complete' and row['claimed_by']!=user and (
                    not piecework or row.get('installation_installer_id')!=user):
                raise TenantHotOrderError('Yalnız sifarişi qəbul edən əməkdaş tamamlaya bilər.',403)
            if action != 'complete' and owner_review and (
                    not policy.is_company_owner() or not policy.allowed('view')):
                raise TenantHotOrderError('Sifarişi yalnız şirkət sahibi təsdiqləyə bilər.',403,'hot_order_owner_review_only')
            cur.execute('''SELECT fingerprint,result FROM saas_hot_order_commands
                WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid''',(tenant,user,request_id))
            previous = cur.fetchone()
            if previous:
                if previous['fingerprint']!=fingerprint:
                    raise TenantHotOrderError('Bu sorğu ID-si başqa əməliyyat üçün istifadə edilib.',409)
                receipt = previous['result']
                if not visible_order_reward(row, policy):
                    receipt = {key: value for key, value in receipt.items()
                        if key not in {'reward_amount','delivery_reward_amount','total_reward_amount','installation_amount',
                                       'reward_entry_id','installation_paid','installation_settled'}}
                return receipt
            if action=='approve' and priced!=pending_installation:
                raise TenantHotOrderError('Montaj təsdiqi üçün ayrıca məbləğ və layihə meneceri tələb olunur.' if pending_installation
                    else 'Bu təsdiq montaj məbləğini dəyişə bilməz.')
            current_version = row['updated_at']
            if isinstance(current_version, str):
                current_version = datetime.fromisoformat(current_version)
            allowed = policy.can_complete(row) if action=='complete' else policy.can_review(row)
            if not allowed or current_version != version:
                raise TenantHotOrderError('Sifariş dəyişib. Siyahını yeniləyin.',409)
            if action=='complete' and owner_review:
                owner_id = fresh.get('company_owner_id')
                if str(owner_id) == str(user):
                    raise TenantHotOrderError('Sahib öz sifarişini təsdiqləyə bilməz.',
                        409,'hot_order_owner_self_review_forbidden')
                from tenant_scoped_access_store import read_access_profile
                from tenant_hot_order_policy import HotOrderPolicy
                from tenant_policy import TenantPolicy
                reviewer = read_access_profile(cur,tenant,owner_id,lock=True) if owner_id is not None else None
                reviewer_policy = HotOrderPolicy(TenantPolicy(reviewer)) if reviewer else None
                if not reviewer_policy or not reviewer_policy.is_company_owner() or not reviewer_policy.can_review_queue():
                    raise TenantHotOrderError('Şirkət sahibi hazırda sifarişi təsdiqləyə bilmir.',
                        409,'hot_order_owner_review_unavailable')
            target = (('submitted' if owner_review or policy.requires_completion_approval() else 'completed')
                      if action == 'complete' else ('completed' if action == 'approve' else 'claimed'))
            if action=='approve' and pending_installation:
                from tenant_scoped_access_store import read_access_profile
                from tenant_hot_order_policy import HotOrderPolicy
                from tenant_policy import TenantPolicy
                candidate = None if manager == int(fresh['company_owner_id']) else read_access_profile(cur,tenant,manager,lock=True)
                candidate_policy = HotOrderPolicy(TenantPolicy(candidate)) if candidate else None
                if not candidate_policy or not candidate_policy.allowed('view') or not candidate_policy.allowed('update'):
                    raise TenantHotOrderError('Layihə meneceri əlçatan deyil.',409,'hot_order_project_manager_unavailable')
                combined_reward_minor(amount, row.get('delivery_reward_minor'))
                target = 'claimed'
                cur.execute('''UPDATE saas_hot_orders SET status='claimed',responsible_id=%s,claimed_by=%s,
                    claimed_at=now(),completed_at=NULL,installation_approved_at=now(),
                    installation_installer_id=claimed_by,installation_paid_minor=%s,
                    installation_paid_delivery_minor=delivery_reward_minor,installation_paid_location=location,
                    installation_result=result_text,result_text='',review_reason='',updated_at=now()
                    WHERE tenant_id=%s::uuid AND id=%s::uuid AND status='submitted' AND installation_approved_at IS NULL
                    RETURNING *''',(manager,manager,amount,tenant,order_id))
            else:
                cur.execute('''UPDATE saas_hot_orders SET status=%s,result_text=%s,review_reason=%s,
                completed_at=CASE WHEN %s='completed' THEN now() ELSE NULL END,updated_at=now()
                WHERE tenant_id=%s::uuid AND id=%s::uuid AND status=%s RETURNING *''',
                    (target,text if action=='complete' else row['result_text'],text if action=='reject' else '',target,tenant,order_id,row['status']))
            changed = cur.fetchone()
            if not changed:
                raise TenantHotOrderError('Sifariş artıq dəyişib.',409)
            # Installation approval preserves the agreed snapshots and installer,
            # but only final order approval can turn either kind of order into a credit.
            if target == 'completed':
                if changed.get('compensation_plan'):
                    from tenant_hot_order_compensation import accrue
                    accrue(cur,fresh,changed)
                elif piecework and action == 'approve' and changed.get('compensation_v2'):
                    entry = accrue_installation_reward(cur, fresh, changed)
                    if entry:
                        changed['installation_reward_entry_id'] = entry
                elif not piecework and (action == 'approve' or not owner_review):
                    entry = accrue_reward(cur, profile, changed)
                    if entry:
                        changed['reward_entry_id'] = entry
            result = public_row(changed,policy)
            cur.execute('''INSERT INTO saas_hot_order_commands (tenant_id,actor_id,request_id,order_id,fingerprint,result)
                VALUES (%s::uuid,%s,%s::uuid,%s::uuid,%s,%s::jsonb)''',(tenant,user,request_id,order_id,fingerprint,json.dumps(result)))
            event_id = str(uuid.uuid4())
            cur.execute('''INSERT INTO saas_tenant_audit_events (id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                VALUES (%s::uuid,%s::uuid,%s,%s,'hot_order',%s,%s::jsonb)''',
                (event_id,tenant,user,'hot_order_'+action,order_id,json.dumps({'result':text,'status':target})))
            event = 'hot_order_completion_requested' if target=='submitted' else 'hot_order_completion_decided'
            notice_target = ((fresh.get('company_owner_id') if owner_review else None)
                             if target=='submitted' else int(row['claimed_by']))
            enqueue_completion_notice(cur,tenant,order_id,event_id,event,notice_target)
        conn.commit()
    return result
