"""Project a bounded number of authorized new-company events into bell/Telegram."""
from tenant_new_company_activity_store import enabled
from tenant_policy import TenantPolicy


def _owner(cur, tenant, actor):
    from tenant_scoped_access_store import read_access_profile

    profile = read_access_profile(cur, tenant, actor, lock=True)
    if (not profile or profile.get('tenant_status') != 'active' or profile.get('role') != 'owner'
            or int(profile.get('company_owner_id') or 0) != actor or not enabled(tenant)):
        return None
    return TenantPolicy(profile)


def _record_visible(cur, tenant, actor, policy, event):
    kind = event['kind']
    if kind == 'task':
        from tenant_crm_native_tasks import _row, task_access_allowed
        row = _row(cur, tenant, str(event['record_id']))
        return bool(row and task_access_allowed(policy,row,actor,'view'))
    if kind == 'deal':
        from tenant_crm_native_access import scoped_sql
        scope,args=scoped_sql(policy.profile,'deals','view','d')
        cur.execute(f"""SELECT 1 FROM saas_crm_native_deals d WHERE d.tenant_id=%s::uuid
          AND d.id=%s::uuid AND d.archived_at IS NULL AND ({scope})""",
                    (tenant, event['record_id'], *args))
        return bool(cur.fetchone())
    return False


def _chat(cur, tenant, actor):
    # Verified owner binding, never the actor ID, a group or a fallback recipient.
    cur.execute("SELECT to_regclass('saas_tenant_telegram_bindings') AS ready")
    if not (cur.fetchone() or {}).get('ready'):
        return None
    cur.execute("""SELECT chat_id FROM saas_tenant_telegram_bindings
      WHERE tenant_id=%s::uuid AND actor_id=%s AND revoked_at IS NULL
        AND verified_at IS NOT NULL AND chat_id>0 FOR SHARE""", (tenant, actor))
    row = cur.fetchone()
    return int(row['chat_id']) if row else None


_KINDS = {'task':('Tapşırıq','tasks'), 'deal':('Sövdələşmə','deals')}
_CHANGES = {'created':'yaradıldı','status':'status dəyişdi','stage':'mərhələ dəyişdi',
            'responsible':'cavabdeh dəyişdi','completed':'tamamlandı'}


def _message(event):
    kind, view = _KINDS[event['kind']]
    changes = ', '.join(_CHANGES[x] for x in event['changes'] if x in _CHANGES)
    return ('Yeni şirkət', kind+': '+changes, '/app?view='+view)


def next_event(tenant):
    """One action slot. A partial/unknown Telegram send is never repeated."""
    if not enabled(tenant):
        return None
    from tenant_platform_core import _connect

    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_new_company_activity_events SET telegram_state='unknown'
            WHERE tenant_id=%s::uuid AND telegram_state='sending'
              AND claim_at<now()-interval '5 minutes'""", (tenant,))
        cur.execute("""SELECT * FROM saas_new_company_activity_events
          WHERE tenant_id=%s::uuid AND (bell_state='pending' OR telegram_state='pending')
          ORDER BY created_at,id LIMIT 1 FOR UPDATE SKIP LOCKED""", (tenant,))
        event = cur.fetchone()
        if not event:
            conn.commit()
            return None
        actor = int(event['recipient_id'])
        policy = _owner(cur, tenant, actor)
        visible = bool(policy and _record_visible(cur, tenant, actor, policy, event))
        chat = _chat(cur, tenant, actor) if visible and event['telegram_state']=='pending' else None
        if visible:
            title, body, url = _message(event)
            if event['bell_state']=='pending':
                cur.execute("""INSERT INTO saas_tenant_notifications
                  (id,tenant_id,telegram_id,event_key,title,body,target_url)
                  VALUES(%s::uuid,%s::uuid,%s,%s,%s,%s,%s)
                  ON CONFLICT(id) DO NOTHING""",
                            (event['id'],tenant,actor,'new_company_activity:'+str(event['id']),title,body,url))
            item = (f'{title}\n{body}\nhttps://crm.pro.az{url}' if chat else '')
        if event['bell_state']=='pending':
            cur.execute("""UPDATE saas_new_company_activity_events SET bell_state=%s
              WHERE tenant_id=%s::uuid AND id=%s::uuid""", ('published' if visible else 'skipped',tenant,event['id']))
        if event['telegram_state']=='pending':
            cur.execute("""UPDATE saas_new_company_activity_events SET telegram_state=%s,claim_at=now()
              WHERE tenant_id=%s::uuid AND id=%s::uuid""", ('sending' if chat else 'skipped',tenant,event['id']))
        conn.commit()
    return {'event': str(event['id']), 'tenant': tenant, 'send':bool(chat), 'recipient_id':chat,
            'text':item if chat else ''}


def finish(item, status):
    if status not in ('delivered','unknown'):
        raise ValueError('Invalid notice result')
    from tenant_platform_core import _connect

    with _connect() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_new_company_activity_events SET telegram_state=%s
          WHERE tenant_id=%s::uuid AND id=%s::uuid AND telegram_state='sending'""",
                    (status,item['tenant'],item['event']))
        conn.commit()


async def deliver(bot, logger):
    import asyncio
    import os
    from tenant_new_company_activity_store import TENANT_ENV
    from tenant_notice_transport import attempt

    tenant = os.environ.get(TENANT_ENV)
    if not tenant:
        return
    for _ in range(5):
        item = await asyncio.to_thread(next_event, tenant)
        if item is None:
            return
        if not item['send']:
            continue
        result = await attempt(item,'telegram',bot,text=lambda i:i['text'],parts=lambda s:[s])
        await asyncio.to_thread(finish,item,'delivered' if result.status=='delivered' else 'unknown')
