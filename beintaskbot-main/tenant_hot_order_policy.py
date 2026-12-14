"""Tenant hot-order decisions; no legacy storage or transport dependencies."""
from dataclasses import dataclass
from typing import TYPE_CHECKING
from tenant_hot_order_reward_policy import reward_amount

if TYPE_CHECKING:
    from tenant_policy import TenantPolicy

def validate_hot_order_settings(company: dict, _members: dict) -> None:
    if 'completion_requires_admin' in company and not isinstance(company['completion_requires_admin'], bool):
        raise ValueError('Tamamlama təsdiqi üçün aktiv/deaktiv seçin.')
    services = company.get('services', [])
    if not isinstance(services, list) or len(services) > 100:
        raise ValueError('Xidmət siyahısı düzgün deyil (maksimum 100).')
    seen = set()
    for service in services:
        if not isinstance(service, dict):
            raise ValueError('Xidmət ayarları düzgün deyil.')
        key, name = service.get('id'), service.get('name')
        if (not isinstance(key, str) or not key.strip() or key != key.strip() or len(key) > 80 or
                key in seen or not isinstance(name, str) or not name.strip() or len(name) > 120 or
                not isinstance(service.get('active', True), bool)):
            raise ValueError('Xidmət ID-si, adı və aktivliyi düzgün deyil.')
        seen.add(key)
        reward_amount(service.get('reward_amount', '0.00'))


@dataclass(frozen=True)
class HotOrderPolicy:
    policy: 'TenantPolicy'

    @property
    def settings(self) -> dict:
        return self.policy.policies.get('hot_orders') or {}

    def allowed(self, action: str) -> bool:
        from tenant_scoped_access import ACTIVE_TENANT_STATUSES, CRUD_ACTIONS

        actor = self.policy.profile
        return (action in CRUD_ACTIONS
                and actor.get('active') is not False
                and actor.get('tenant_status', 'active') in ACTIVE_TENANT_STATUSES
                and self.policy.allows_action('hot_orders', action))

    def services(self) -> list[dict]:
        if not (self.allowed('view') or self.allowed('create')):
            return []
        return [dict(service) for service in self.settings.get('services', []) if service.get('active', True)]

    def owns_tenant(self, order: dict) -> bool:
        tenant = self.policy.profile.get('tenant_id')
        return bool(tenant and str(tenant) == str(order.get('tenant_id'))
                    and order.get('archived_at') is None)

    def can_delete(self, order: dict) -> bool:
        return self.owns_tenant(order) and self.allowed('delete')

    def can_view(self, order: dict) -> bool:
        return self.owns_tenant(order) and self.allowed('view')

    def can_update(self, order: dict) -> bool:
        return self.owns_tenant(order) and self.allowed('update')

    def can_claim(self, order: dict) -> bool:
        responsible = order.get('responsible_id')
        return (self.can_update(order) and order.get('status') == 'open'
                and (responsible is None or str(responsible) == str(self.policy.profile.get('telegram_id'))))

    def can_edit(self, order: dict) -> bool:
        return self.can_update(order) and order.get('status') in {'open', 'claimed'}

    def can_cancel(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'open') or self.can_complete(order)

    def can_release(self, order: dict) -> bool:
        return self.can_complete(order)

    def can_complete(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'claimed'
                and order.get('claimed_by') == self.policy.profile.get('telegram_id'))

    def can_review(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'submitted'
                and order.get('claimed_by') != self.policy.profile.get('telegram_id'))

    def capabilities(self) -> dict:
        return {'settings_only': False, 'api_available': True,
                'can_create': self.allowed('create'), 'can_claim': self.allowed('update'),
                'completion_requires_admin': self.requires_completion_approval(),
                'services': self.services()}

    def requires_completion_approval(self) -> bool:
        return self.settings.get('completion_requires_admin', True) is True
