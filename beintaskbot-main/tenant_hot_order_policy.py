"""Tenant hot-order decisions; no legacy storage or transport dependencies."""
from dataclasses import dataclass
import re
import unicodedata
from typing import TYPE_CHECKING
from tenant_hot_order_reward_policy import delivery_reward_minor, format_reward, installation_amount, reward_amount

if TYPE_CHECKING:
    from tenant_policy import TenantPolicy

DEFAULT_ORDER_LOCATIONS = (
    ('baku','Bakı'), ('sumqayit','Sumqayıt'), ('absheron','Abşeron'), ('rayon','Rayon'),
)


def order_locations(settings: dict, *, include_delivery_reward=False, active_only=False) -> list[dict]:
    if 'locations' not in settings:
        return [{'id': key, 'name': name} for key, name in DEFAULT_ORDER_LOCATIONS]
    saved = settings['locations']
    result = []
    for row in saved if isinstance(saved, list) else ():
        if active_only and row.get('active', True) is not True:
            continue
        item = {'id': row['id'], 'name': row['name']}
        if include_delivery_reward and 'delivery_reward_amount' in row:
            minor = delivery_reward_minor(row['delivery_reward_amount'])
            item['delivery_reward_amount'] = format_reward(minor) if minor is not None else None
        result.append(item)
    return result


def valid_location_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', value) is not None


def validate_order_locations(rows: object) -> None:
    if not isinstance(rows, list) or len(rows) > 100:
        raise ValueError('Şəhər və rayon siyahısı düzgün deyil (maksimum 100).')
    ids, names = set(), set()
    for row in rows:
        if (not isinstance(row, dict) or not {'id','name'} <= set(row)
                or set(row) - {'id','name','active','delivery_reward_amount'}
                or not valid_location_id(row['id']) or not isinstance(row.get('active', True), bool)):
            raise ValueError('Şəhər və ya rayon düzgün deyil.')
        delivery_reward_minor(row.get('delivery_reward_amount'))
        key, name = row['id'], row['name']
        if (not isinstance(name,str) or not 1 <= len(name) <= 80 or name != name.strip()
                or any(unicodedata.category(char).startswith('C') for char in name)):
            raise ValueError('Şəhər və rayonun adını düzgün yazın.')
        label = unicodedata.normalize('NFC', ' '.join(name.split())).casefold()
        if key in ids or label in names:
            raise ValueError('Şəhər və rayon siyahısında təkrar var.')
        ids.add(key)
        names.add(label)


def validate_hot_order_settings(company: dict, _members: dict) -> None:
    if 'compensation_enabled' in company and type(company['compensation_enabled']) is not bool:
        raise ValueError('Yeni sifariş haqqı qaydası aktiv və ya deaktiv olmalıdır.')
    if 'locations' in company:
        validate_order_locations(company['locations'])
    if 'completion_reviewer' in company and company['completion_reviewer'] not in ('owner', 'existing'):
        raise ValueError('Sifarişin təsdiq qaydası düzgün deyil.')
    if 'completion_requires_admin' in company and not isinstance(company['completion_requires_admin'], bool):
        raise ValueError('Tamamlama təsdiqi üçün aktiv/deaktiv seçin.')
    services = company.get('services', [])
    if not isinstance(services, list) or len(services) > 100:
        raise ValueError('Xidmət siyahısı düzgün deyil (maksimum 100).')
    seen = set()
    catalog_locations = {location["id"] for location in order_locations(company)}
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
        if 'installation_rates' in service:
            rates = service['installation_rates']
            if not isinstance(rates, dict) or set(rates) - catalog_locations:
                raise ValueError('Montaj üçün aktiv şəhər və ya rayon seçin.')
            for amount in rates.values():
                installation_amount(amount)


@dataclass(frozen=True)
class HotOrderPolicy:
    policy: 'TenantPolicy'

    @property
    def settings(self) -> dict:
        return self.policy.policies.get('hot_orders') or {}

    def compensation_enabled(self) -> bool:
        # This is policy for the current tenant, not a global runtime default.
        return self.settings.get('compensation_enabled') is True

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
        services = [dict(service) for service in self.settings.get('services', []) if service.get('active', True)]
        for service in services:
            if not self.compensation_enabled() or not self.is_company_owner():
                service.pop('installation_rates', None)
            if self.compensation_enabled() and not self.is_company_owner():
                service.pop('reward_amount', None)
        return services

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

    def can_reopen(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'cancelled'
                and not order.get('completed_at') and not order.get('reward_entry_id')
                and not order.get('installation_reward_entry_id'))

    def can_cancel(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'open') or self.can_complete(order)

    def can_release(self, order: dict) -> bool:
        return self.can_complete(order)

    def can_complete(self, order: dict) -> bool:
        return (self.can_update(order) and order.get('status') == 'claimed'
                and order.get('claimed_by') == self.policy.profile.get('telegram_id'))

    def requires_owner_for(self, order: dict) -> bool:
        return (bool(order.get('compensation_plan')) or order.get('compensation_v2') is True or order.get('installation_rates') is not None
                or order.get('delivery_reward_minor') is not None
                or self.owner_only_review())

    def owner_only_review(self) -> bool:
        return self.settings.get('completion_reviewer') == 'owner'

    def is_company_owner(self) -> bool:
        profile = self.policy.profile
        return (profile.get('role') == 'owner' and profile.get('company_owner_id') is not None
                and str(profile['company_owner_id']) == str(profile.get('telegram_id')))

    def can_review_queue(self) -> bool:
        return self.allowed('update') and (not self.owner_only_review()
                or self.is_company_owner() and self.allowed('view'))

    def can_review(self, order: dict) -> bool:
        return (self.owns_tenant(order) and self.can_review_queue() and order.get('status') == 'submitted'
                and (not self.requires_owner_for(order) or self.is_company_owner())
                and order.get('claimed_by') != self.policy.profile.get('telegram_id'))

    def capabilities(self) -> dict:
        return {'settings_only': False, 'api_available': True,
                'can_create': self.allowed('create'), 'can_claim': self.allowed('update'),
                'completion_requires_admin': self.requires_completion_approval(),
                'can_review': self.can_review_queue(),
                'compensation_enabled': self.compensation_enabled(),
                'services': self.services(),
                'locations': order_locations(self.settings,
                    include_delivery_reward=self.compensation_enabled() and self.is_company_owner(), active_only=True)
                if self.allowed('view') or self.allowed('create') else []}

    def requires_completion_approval(self) -> bool:
        # Untouched tenants and historical non-compensation orders retain their configuration.
        # Configured compensation is separately fenced at the order by requires_owner_for().
        return self.owner_only_review() or self.settings.get('completion_requires_admin', True) is True
