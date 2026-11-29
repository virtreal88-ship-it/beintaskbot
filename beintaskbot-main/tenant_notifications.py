"""Tenant notification preferences; no transport or legacy side effects here."""

CHANNELS = ('telegram', 'push', 'internal')
EVENTS = {
    'deal_completion_requested': {'label': 'Sövdələşmə tamamlanması üçün təsdiq', 'module': 'deals', 'roles': ('owner', 'admin')},
    'new_lead': {'label': 'Yeni sövdələşmə', 'module': 'deals', 'roles': ('owner', 'admin', 'manager')},
    'incoming_message': {'label': 'Yeni mesaj', 'module': 'dialogs', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    'task_assigned': {'label': 'Yeni tapşırıq', 'module': 'tasks', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    'task_overdue': {'label': 'Gecikmiş tapşırıq', 'module': 'tasks', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    'task_approval_requested': {'label': 'Tapşırıq yaradılması üçün təsdiq', 'module': 'tasks', 'roles': ('owner', 'admin')},
    'task_completion_requested': {'label': 'Tapşırıq tamamlanması üçün təsdiq', 'module': 'tasks', 'roles': ('owner', 'admin')},
    'task_approval_decided': {'label': 'Tapşırıq təsdiqinin nəticəsi', 'module': 'tasks', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    'hot_order_available': {'label': 'Yeni isti sifariş', 'module': 'hot_orders', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker', 'master')},
    'hot_order_completion_requested': {'label': 'İsti sifarişin tamamlanması üçün təsdiq', 'module': 'hot_orders', 'roles': ('owner', 'admin')},
    'hot_order_completion_decided': {'label': 'İsti sifariş təsdiqinin nəticəsi', 'module': 'hot_orders', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker', 'master')},
    'linear_done': {'label': 'Linear tapşırığı tamamlandı', 'module': 'linear', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    'linear_status_changed': {'label': 'Linear seçilmiş statusa keçdi', 'module': 'linear', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
    # Risk alerts are deliberately a separate, owner-only opt-in. Telegram is
    # not a supported channel for this event.
    'proactive_risk': {'label': 'Risk yoxlaması tələb olunur', 'module': 'settings',
                       'roles': ('owner',), 'channels': ('internal', 'push')},
    'ai_developer_consultation': {'label': 'AI tərtibatçı məsləhəti', 'module': 'support', 'roles': ('owner', 'admin', 'manager', 'operator', 'worker')},
}


def notification_catalog() -> list[dict]:
    """Single catalog for both the editor and server recipient checks."""
    return [{'key': key, **value, 'roles': list(value['roles']),
             'channels': list(value.get('channels', CHANNELS))}
            for key, value in EVENTS.items()]


def validate_notification_preferences(value: object) -> None:
    if not isinstance(value, dict):
        raise ValueError('Bildiriş ayarları obyekt olmalıdır.')
    for event, channels in value.items():
        if event not in EVENTS or not isinstance(channels, dict):
            raise ValueError('Bildiriş növü düzgün deyil.')
        allowed = EVENTS[event].get('channels', CHANNELS)
        if any(channel not in allowed or not isinstance(enabled, bool)
               for channel, enabled in channels.items()):
            raise ValueError('Bildiriş kanalı üçün aktiv/deaktiv seçin.')


def available_notification_events(policy) -> list[str]:
    return [key for key, event in EVENTS.items()
            if policy.profile.get('role') in event['roles'] and policy.allows(event['module'])]


def notification_channels(policy, *, event: str, tenant_id: str, dialog_push_verified=False) -> list[str]:
    """Fail closed. Callers must ALSO authorize the event's task/deal/service.

    This determines preferences, not resource ownership or device ownership.
    Unconfigured employees receive nothing; old global flags never opt them in.
    """
    profile = policy.profile
    if not tenant_id or str(profile.get('tenant_id')) != str(tenant_id):
        return []
    available = event in available_notification_events(policy)
    # Coarse module access intentionally denies scoped members. For a verified
    # inbound source, honor their existing explicit Push preference.
    scoped_push = (dialog_push_verified and event == 'incoming_message'
                   and profile.get('role') in EVENTS[event]['roles']
                   and policy.allows_action('dialogs', 'view'))
    if not available and not scoped_push:
        return []
    company = {**(profile.get('notification_rules') or {}), **(policy.policies.get('notifications') or {})}
    if company.get(event, True) is not True:
        return []
    preferences = policy.member_settings.get('notifications') or {}
    channels = preferences.get(event) or {}
    allowed = EVENTS[event].get('channels', CHANNELS)
    return [channel for channel in allowed
            if (available or channel == 'push') and channels.get(channel) is True and company.get(channel, True) is True]
