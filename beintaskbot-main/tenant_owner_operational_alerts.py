"""Owner-only, incident-deduplicated alerts from existing CRM queues and receipts."""
import asyncio
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import json
from uuid import uuid4

from tenant_notice_transport import attempt

MIN_COUNT = 3
CAP = 20
DIALOG_OPERATION_LABELS = {
    'dialog_history': 'чтение истории диалогов',
    'dialog_accept': 'принятие диалога',
    'dialog_start': 'повторное открытие диалога',
    'dialog_close': 'завершение диалога',
}
SIGNS = {
    'send': ('Проверить отправку сообщений', (
        ("saas_chat_send_receipts", """state IN ('sending','unknown') AND
          updated_at >= now()-interval '30 minutes' AND
          (state='unknown' OR updated_at < now()-interval '5 minutes')"""),)),
    'queue': ('Проверить очередь синхронизации CRM', (
        ("saas_crm_sync_outbox", """state IN ('pending','processing') AND
          created_at < now()-interval '5 minutes' AND
          ((state='pending' AND next_attempt_at < now()-interval '5 minutes')
           OR (state='processing' AND lease_until < now()-interval '5 minutes'))"""),
        ("saas_crm_scalar_outbox", """state IN ('pending','processing')
          AND updated_at < now()-interval '5 minutes'"""),
        ("saas_crm_relation_outbox", """state IN ('pending','processing') AND
          updated_at < now()-interval '5 minutes' AND next_attempt_at < now()-interval '5 minutes'"""))),
    'sync': ('Проверить ошибки синхронизации CRM', (
        ("saas_crm_sync_outbox", """state IN ('failed','conflict','unknown') AND
          updated_at >= now()-interval '30 minutes'"""),
        ("saas_crm_scalar_outbox", """state IN ('conflict','unknown','needs_verification') AND
          updated_at >= now()-interval '30 minutes'"""),
        ("saas_crm_relation_outbox", """state IN ('conflict','unknown') AND
          updated_at >= now()-interval '30 minutes'"""))),
    # Internal hot-order employee reward ledger only; this is not a payment-provider reconciliation.
    'hot_order_reward': ('Проверить начисления по завершённым заказам', ()),
    'dialog_list': ('Проверить список CRM «Диалоги»', ()),
}
# This projection deliberately excludes identifiers, field values, and provider payloads.
_SYNC_FIELDS = (
    "provider, entity_type AS entity, 'legacy' AS operation",
    "provider, entity_type AS entity, source_action AS operation",
    "'kommo' AS provider, changed_type AS entity, relation AS operation",
)
_SYNC_PROVIDER = {'kommo':'Kommo', 'beinsystems':'BeinSystems'}
_SYNC_ENTITY = {'contact':'контакт', 'deal':'сделка'}
_SYNC_OPERATION = {'create':'создание', 'update':'изменение полей',
                   'deal_contact':'связь сделки с контактом', 'contact_company':'связь контакта с компанией'}
_SYNC_STATE = {'failed':'ошибка', 'conflict':'конфликт', 'unknown':'не подтверждено',
               'needs_verification':'нужна сверка'}
_SYNC_REASON = {
    'both_sides_changed':'запись изменили с обеих сторон',
    'scalar_remote_changed':'внешняя запись изменилась перед отправкой',
    'scalar_readback_conflict':'проверка после отправки обнаружила расхождение полей',
    'relation_readback_conflict':'проверка после отправки обнаружила другую связь',
    'relation_remote_conflict':'внешняя связь уже изменилась',
    'relation_validation_conflict':'не удалось проверить связь',
    'legacy_scoped_revision_conflict':'версия записи изменилась',
    'provider_http_400':'внешняя система отклонила запрос',
    'provider_http_401':'внешняя система не подтвердила авторизацию',
    'provider_http_403':'внешняя система отказала в доступе',
    'provider_http_404':'внешняя запись не найдена',
    'provider_http_409':'внешняя система сообщила о конфликте',
    'provider_http_422':'внешняя система не приняла данные',
    **dict.fromkeys(('kommo_create_outcome_unknown','provider_create_outcome_unknown'),
                    'создание записи не подтверждено'),
    **dict.fromkeys(('legacy_outcome_unknown','scalar_outcome_unknown','relation_outcome_unknown'),
                    'результат отправки не подтверждён'),
    **dict.fromkeys(('scalar_previous_outcome_unknown','scalar_legacy_outcome_unknown',
                     'legacy_historical_attempt_unverified','relation_readback_unknown'),
                    'нужно сверить результат предыдущей операции'),
}

# Delivery states are evidence of CRM uncertainty, not evidence of customer
# non-delivery. Aged-out samples are not presented as repaired records.


def transition(state, count, now, owner, incident_factory=uuid4):
    """Two observations span at least 55s; gaps over 180s break corroboration."""
    bad = count >= MIN_COUNT
    current = dict(state or {})
    symptom = 'bad' if bad else 'good'
    elapsed = now - current.get('sample_time', now)
    if elapsed < 0:
        return current, None
    if current.get('sample') != symptom or elapsed > 180:
        current.update(sample=symptom, sample_time=now)
        return current, None
    if elapsed < 55:
        return current, None
    current['sample_time'] = now
    if bad and not current.get('incident'):
        incident = str(incident_factory())
        current.update(incident=incident, recipient=owner, acknowledged=False)
        return current, dict(incident=incident, recipient_id=owner, kind='down', count=count, send=True)
    if not bad and current.get('incident'):
        incident = current.pop('incident')
        recipient = current.pop('recipient', None)
        acknowledged = current.pop('acknowledged', False)
        if acknowledged and recipient == owner:
            return current, dict(incident=incident, recipient_id=owner, kind='up', send=True)
    return current, None


def dialog_list_failure(error):
    """Only unexpected server failures from the exact CRM list read qualify."""
    if isinstance(error, (asyncio.CancelledError, TimeoutError, OSError, ConnectionError)):
        return False
    try:
        from tenant_operator_list_access import ListAccessRevalidationError
        if isinstance(error, ListAccessRevalidationError):
            return True
    except Exception:
        pass
    status = getattr(error, 'status', getattr(error, 'status_code', None))
    if type(status) is int and 400 <= status < 500:
        return False
    try:
        from tenant_linear_policy import TenantLinearError
        if isinstance(error, TenantLinearError) and error.status < 500:
            return False
    except Exception:
        pass
    return True


def dialog_operation_failure(error):
    """Exclude expected denials, input errors, cancellations, and network exits."""
    if isinstance(error, (asyncio.CancelledError, TimeoutError, OSError, ConnectionError,
                          TypeError, ValueError, KeyError)):
        return False
    status = getattr(error, 'status', getattr(error, 'status_code', None))
    if type(status) is int and 400 <= status < 500:
        return False
    try:
        from tenant_linear_policy import TenantLinearError
        if isinstance(error, TenantLinearError) and error.status < 500:
            return False
    except Exception:
        pass
    return True


def is_dialog_list_request(resource, method, query):
    return resource == 'dialogs' and method == 'GET' and query.get('colleague_options') != '1'


def dialog_list_transition(state, failed, now, owner, incident_factory=uuid4):
    """Use actual list outcomes as samples; two failures/successes must span 55s."""
    if type(failed) is not bool:
        return dict(state or {}), None
    current, item = transition(state, MIN_COUNT if failed else 0, now, owner, incident_factory)
    if item:
        current['pending'] = dict(item)
    elif not failed and not current.get('incident'):
        pending = current.get('pending')
        if isinstance(pending, dict) and pending.get('kind') == 'down':
            current.pop('pending', None)
    return current, item


def observe_dialog_list(tenant, *, failed, now=None):
    """Record only the configured tenant's authorized CRM list outcome."""
    from tenant_beinsystems_operator_access import configured_workspace_id
    tenant = str(tenant or '')
    configured = str(configured_workspace_id() or '')
    if not tenant or tenant != configured or type(failed) is not bool:
        return
    from tenant_connect_health import _owner
    now = int(datetime.now(timezone.utc).timestamp()) if now is None else int(now)
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return
        cur.execute("""INSERT INTO saas_owner_operational_alert_checkpoints(tenant_id,signal)
          VALUES(%s::uuid,'dialog_list') ON CONFLICT DO NOTHING""", (tenant,))
        cur.execute("""SELECT value FROM saas_owner_operational_alert_checkpoints
          WHERE tenant_id=%s::uuid AND signal='dialog_list' FOR UPDATE""", (tenant,))
        row = cur.fetchone()
        if row is None:
            return
        state = row['value']
        result, _ = dialog_list_transition(state, failed, now, owner)
        if result != state:
            cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND signal='dialog_list'""", (json.dumps(result),tenant))


def dialog_operation_transition(state, failed, now, owner, signal, incident_factory=uuid4):
    """Two confirmed samples dedupe per operation; only its own success recovers."""
    if signal not in DIALOG_OPERATION_LABELS or type(failed) is not bool:
        return dict(state or {}), None
    current, item = transition(state, MIN_COUNT if failed else 0, now, owner, incident_factory)
    if item:
        current['pending'] = dict(item)
    elif not failed and not current.get('incident'):
        pending = current.get('pending')
        if isinstance(pending, dict) and pending.get('kind') == 'down':
            current.pop('pending', None)
    return current, item


def observe_dialog_operation(tenant, signal, *, failed, now=None):
    """Persist only low-data outcomes for the configured workspace and operation."""
    from tenant_beinsystems_operator_access import configured_workspace_id
    tenant = str(tenant or '')
    configured = str(configured_workspace_id() or '')
    if not tenant or tenant != configured or signal not in DIALOG_OPERATION_LABELS or type(failed) is not bool:
        return
    from tenant_connect_health import _owner
    now = int(datetime.now(timezone.utc).timestamp()) if now is None else int(now)
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return
        cur.execute("""INSERT INTO saas_owner_operational_alert_checkpoints(tenant_id,signal)
          VALUES(%s::uuid,%s) ON CONFLICT DO NOTHING""", (tenant,signal))
        cur.execute("""SELECT value FROM saas_owner_operational_alert_checkpoints
          WHERE tenant_id=%s::uuid AND signal=%s FOR UPDATE""", (tenant,signal))
        row = cur.fetchone()
        if row is None:
            return
        state = row['value']
        result, _ = dialog_operation_transition(state, failed, now, owner, signal)
        if result != state:
            cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND signal=%s""", (json.dumps(result),tenant,signal))


def _claim_dialog_operation(tenant, signal):
    if signal not in DIALOG_OPERATION_LABELS:
        return None
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return None
        cur.execute("""SELECT value FROM saas_owner_operational_alert_checkpoints
          WHERE tenant_id=%s::uuid AND signal=%s FOR UPDATE""", (tenant,signal))
        row = cur.fetchone()
        if row is None:
            return None
        state = dict(row['value'] or {})
        item = state.pop('pending', None)
        if item is None:
            return None
        if not isinstance(item, dict) or item.get('recipient_id') != owner:
            cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND signal=%s""", (json.dumps(state),tenant,signal))
            return None
        cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
          WHERE tenant_id=%s::uuid AND signal=%s""", (json.dumps(state),tenant,signal))
        return item


def _claim_dialog_list(tenant):
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return None
        cur.execute("""SELECT value FROM saas_owner_operational_alert_checkpoints
          WHERE tenant_id=%s::uuid AND signal='dialog_list' FOR UPDATE""", (tenant,))
        row = cur.fetchone()
        if row is None:
            return None
        state = dict(row['value'] or {})
        item = state.pop('pending', None)
        if item is None:
            return None
        if not isinstance(item, dict) or item.get('recipient_id') != owner:
            cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND signal='dialog_list'""", (json.dumps(state),tenant))
            return None
        cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
          WHERE tenant_id=%s::uuid AND signal='dialog_list'""", (json.dumps(state),tenant))
        return item


def _db():
    from tenant_platform_core import _connect
    return _connect(connect_timeout=3, options="-c lock_timeout=300 -c statement_timeout=1200")


def _count(cur, tenant, signal):
    # Completed orders with a positive snapshotted reward must point to the
    # matching credit entry from the same tenant. Both writes are atomic in
    # completion_command; zero-reward and pre-feature historical orders are excluded.
    if signal == 'hot_order_reward':
        for table in ('saas_hot_orders', 'saas_finance_entries'):
            cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (table,))
            if not (cur.fetchone() or {}).get('ready'):
                return None
        cur.execute("""SELECT count(*) AS n FROM (
          SELECT 1 FROM saas_hot_orders o
          LEFT JOIN saas_finance_entries f
            ON f.tenant_id=o.tenant_id AND f.hot_order_id=o.id
          WHERE o.tenant_id=%s::uuid AND o.status='completed' AND o.reward_minor>0
            AND (o.reward_entry_id IS NULL OR f.id IS NULL
              OR f.id IS DISTINCT FROM o.reward_entry_id
              OR f.kind IS DISTINCT FROM 'credit'
              OR f.member_id IS DISTINCT FROM o.claimed_by
              OR f.amount_minor IS DISTINCT FROM o.reward_minor)
          LIMIT %s
        ) mismatches""", (tenant, CAP+1))
        return int(cur.fetchone()['n'])
    total = 0
    for table, predicates in SIGNS[signal][1]:
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (table,))
        if not (cur.fetchone() or {}).get('ready'):
            # Missing evidence cannot clear an existing alert.
            return None
        cur.execute(f"""SELECT count(*) AS n FROM (
          SELECT 1 FROM {table} WHERE tenant_id=%s::uuid AND {predicates}
          LIMIT %s
        ) recent""", (tenant, CAP+1-total))
        total += int(cur.fetchone()['n'])
        if total > CAP:
            break
    return total


def _sync_sample(cur, tenant):
    rows = []
    for (table, predicates), fields in zip(SIGNS['sync'][1], _SYNC_FIELDS):
        cur.execute("SELECT to_regclass(%s) IS NOT NULL AS ready", (table,))
        if not (cur.fetchone() or {}).get('ready'):
            return None
        cur.execute(f'''SELECT {fields}, state, error_code FROM {table}
          WHERE tenant_id=%s::uuid AND {predicates}
          LIMIT %s''', (tenant, CAP+1-len(rows)))
        rows.extend(cur.fetchall())
        if len(rows) > CAP:
            break
    return rows


def _sync_groups(rows):
    groups = Counter()
    for row in rows:
        provider = _SYNC_PROVIDER.get(row.get('provider'), 'Источник не указан')
        entity = _SYNC_ENTITY.get(row.get('entity'), 'запись CRM')
        operation = _SYNC_OPERATION.get(row.get('operation'))
        target = f"{entity}, {operation}" if operation else entity
        status = _SYNC_STATE.get(row.get('state'), 'статус не указан')
        reason = _SYNC_REASON.get(row.get('error_code'), 'причина не уточнена')
        groups[provider, target, status, reason] += 1
    return groups


def _step(tenant, signal, now):
    from tenant_connect_health import _owner
    with _db() as conn, conn.cursor() as cur:
        owner = _owner(cur, tenant)
        if owner is None:
            return None
        if signal == 'sync':
            sample = _sync_sample(cur, tenant)
            if sample is None:
                return None
            value = len(sample)
        else:
            value = _count(cur, tenant, signal)
            if value is None:
                return None
        cur.execute("""INSERT INTO saas_owner_operational_alert_checkpoints(tenant_id,signal)
          VALUES(%s::uuid,%s) ON CONFLICT DO NOTHING""", (tenant, signal))
        cur.execute("""SELECT value FROM saas_owner_operational_alert_checkpoints
          WHERE tenant_id=%s::uuid AND signal=%s FOR UPDATE""", (tenant,signal))
        row = cur.fetchone()
        if row is None:
            return None
        state = row['value']
        result, item = transition(state, value, now, owner)
        if result != state:
            cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET value=%s::jsonb,updated_at=now()
              WHERE tenant_id=%s::uuid AND signal=%s""", (json.dumps(result),tenant,signal))
        if signal == 'sync' and item:
            # The same bounded sample drives the alert and its wording. A
            # below-threshold recovery is not proof that all writes succeeded.
            item['count'] = value
            if sample:
                item['sync_groups'] = _sync_groups(sample)
        return item


def _confirm(tenant, signal, item):
    with _db() as conn, conn.cursor() as cur:
        cur.execute("""UPDATE saas_owner_operational_alert_checkpoints SET
          value=jsonb_set(value,'{acknowledged}','true'::jsonb),updated_at=now()
          WHERE tenant_id=%s::uuid AND signal=%s AND value->>'incident'=%s
          AND value->>'recipient'=%s""", (tenant,signal,item['incident'],str(item['recipient_id'])))


def _still_owner(tenant, item):
    from tenant_connect_health import _owner
    from tenant_beinsystems_operator_access import configured_workspace_id
    if configured_workspace_id() != tenant:
        return False
    with _db() as conn, conn.cursor() as cur:
        return _owner(cur, tenant) == item['recipient_id']


def _sync_message(item):
    issue = 'Ошибки или неподтверждённые изменения за последние 30 минут'
    check = ('Проверьте операции в CRM и в системе назначения. '
             'При конфликте сравните обе версии. '
             'Не повторяйте неподтверждённую операцию до сверки.')
    count = item.get('count')
    if item['kind'] == 'up':
        if count == 0:
            title = 'CRM · Активной тревоги нет: синхронизация'
            detail = 'За последние 30 минут новых ошибок или неподтверждённых изменений не обнаружено.'
        else:
            title = 'CRM · Тревога снята: синхронизация'
            detail = (f"{issue}: {count}. Отдельные проблемы остаются."
                      if type(count) is int and count > 0 else
                      'Текущие проверки не показывают массовой проблемы.')
        caution = 'Это не подтверждает, что прежние изменения сохранились.'
    else:
        title = 'CRM · Есть проблема: ошибки синхронизации'
        detail = f"{issue}: {CAP if count > CAP else count}{'+' if count > CAP else ''}."
        caution = ''
    lines = [title, detail]
    groups = item.get('sync_groups')
    if groups:
        selected = sorted(groups.items(), key=lambda entry: (-entry[1], entry[0]))[:5]
        lines.extend(f"{n} × {provider}: {target}, {status}. Причина: {reason}."
                     for (provider, target, status, reason), n in selected)
        if count > CAP:
            lines.append('Показана часть записей.')
        elif len(groups) > len(selected):
            lines.append(f"Другие записи: {count - sum(n for _, n in selected)}.")
    if caution:
        lines.append(caution)
    return '\n'.join([*lines, f'Что делать: {check}', 'https://crm.pro.az/app'])


def _message(signal, item):
    if signal == 'sync':
        return _sync_message(item)
    label = DIALOG_OPERATION_LABELS.get(signal, SIGNS.get(signal, ('', ()))[0])
    if signal in DIALOG_OPERATION_LABELS:
        at = datetime.now(ZoneInfo('Asia/Baku')).strftime('%Y-%m-%d %H:%M')
        detail = 'восстановлено' if item['kind'] == 'up' else 'устойчивый сбой'
        return f"CRM: {detail}: {label}. Область: рабочее пространство CRM. Время Баку: {at}. https://crm.pro.az/app"
    if signal == 'dialog_list':
        at = datetime.now(ZoneInfo('Asia/Baku')).strftime('%Y-%m-%d %H:%M')
        detail = ('снова успешно загружается' if item['kind'] == 'up'
                  else 'устойчивые ошибки при чтении')
        return f"CRM: список «Диалоги» {detail}. Время Баку: {at}. https://crm.pro.az/app"
    if signal == 'hot_order_reward':
        at = datetime.now(ZoneInfo('Asia/Baku')).strftime('%Y-%m-%d %H:%M')
        detail = 'сверка начислений по завершённым заказам восстановлена' if item['kind'] == 'up' else 'устойчивая ошибка сверки начислений по завершённым заказам'
        return f"CRM: {detail}. Область: рабочее пространство CRM. Время Баку: {at}. https://crm.pro.az/app"
    if item['kind'] == 'up':
        return f"CRM: порог по сигналу «{label}» больше не превышен. Это не подтверждает доставку или обработку отдельных записей."
    count = f"{CAP}+" if item['count'] > CAP else str(item['count'])
    details = {
        'send':'Не подтверждено принятие провайдером или отправка зависла',
        'queue':'Задания задержаны минимум на 5 минут',
        'hot_order_reward':'завершённые заказы и связанные внутренние начисления не согласованы',
    }[signal]
    return f"CRM: {label}. {details}: {count}.\nhttps://crm.pro.az/app"


async def deliver(bot, logger):
    from tenant_beinsystems_operator_access import configured_workspace_id
    tenant = configured_workspace_id()
    if bot is None or not tenant:
        return
    for signal in (*SIGNS, *DIALOG_OPERATION_LABELS):
        try:
            if signal == 'dialog_list':
                item = await asyncio.to_thread(_claim_dialog_list, tenant)
            elif signal in DIALOG_OPERATION_LABELS:
                item = await asyncio.to_thread(_claim_dialog_operation, tenant, signal)
            else:
                item = await asyncio.to_thread(_step, tenant, signal, int(datetime.now(timezone.utc).timestamp()))
            if not item or not await asyncio.to_thread(_still_owner, tenant, item):
                continue
            result = await asyncio.wait_for(
                attempt(item, 'telegram', bot, text=lambda item: _message(signal, item),
                        parts=lambda text: [text]), timeout=12)
            if result.status == 'delivered' and result.message_id:
                if item['kind'] == 'down':
                    await asyncio.to_thread(_confirm, tenant, signal, item)
            else:
                logger.warning("Owner CRM incident notice not acknowledged; no replay (%s)", signal)
        except Exception:
            # Fixed label only: do not leak SQL or transport exception payloads.
            logger.warning("Owner CRM incident check unavailable (%s)", signal)
