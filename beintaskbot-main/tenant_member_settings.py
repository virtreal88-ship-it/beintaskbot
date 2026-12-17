"""Sparse employee settings on the existing tenant workflow policy."""
import hashlib
import json

from tenant_notifications import notification_catalog, validate_notification_preferences
from tenant_policy import policy_values
from tenant_member_access import PERSONAL_MODULE_PAGES, validate_hidden_module_pages

SETTING_FLAGS = frozenset({'ai_enabled', 'ai_agents_manage', 'creation_requires_admin',
    'completion_requires_admin', 'deal_completion_requires_admin'})
SETTING_FIELDS = SETTING_FLAGS | {'notifications','hidden_module_pages'}
# Provider-specific grants are edited from their integration panel. Resource
# bindings such as pipeline/team IDs are not part of this employee patch.
PERMISSION_MODULES = frozenset({'tasks', 'deals', 'customers', 'dialogs', 'support',
    'finance', 'employees', 'integrations', 'settings', 'night_report', 'linear'})
NOTIFICATION_KEYS = frozenset(item['key'] for item in notification_catalog())


def editable_permission_modules(tenant_id):
    from tenant_beinsystems_operator_access import is_operator_workspace
    if is_operator_workspace(tenant_id):
        return PERMISSION_MODULES | {'operator_data:view', 'operator_api'}
    return PERMISSION_MODULES


def settings_snapshot(workflow, target):
    policies = policy_values(workflow or {})
    settings = (policies.get('members') or {}).get(str(target['telegram_id']), {})
    values = {key: value for key, value in settings.items() if key in SETTING_FIELDS}
    if 'notifications' in values:
        values['notifications'] = {k: v for k, v in values['notifications'].items() if k in NOTIFICATION_KEYS}
    task = policies.get('task_approval') or {}
    defaults = {'ai_enabled': target.get('role') == 'owner', 'ai_agents_manage': target.get('role') == 'owner',
        'creation_requires_admin': task.get('creation_requires_admin', False),
        'completion_requires_admin': task.get('completion_requires_admin', False),
        'deal_completion_requires_admin': (policies.get('deal_completion') or {}).get('requires_admin', False)}
    version = hashlib.sha256(json.dumps([values, defaults], sort_keys=True,
        separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
    events = [item for item in notification_catalog() if item['key'] in NOTIFICATION_KEYS
              and target.get('role') in item['roles']]
    return {'values': values, 'defaults': defaults,
            'notifications': events, 'module_pages': list(PERSONAL_MODULE_PAGES), 'version': version}


def apply_settings_patch(cur, *, tenant_id, owner_id, target, workflow, patch):
    from tenant_member_store import MemberCardError
    from tenant_platform_core import _json
    if (not isinstance(patch, dict) or set(patch) != {'expected_version', 'changes'}
            or not isinstance(patch['changes'], dict) or not patch['changes']
            or set(patch['changes']) - SETTING_FIELDS):
        raise MemberCardError('member_card_invalid', fields={'work_settings': 'invalid'})
    snapshot = settings_snapshot(workflow, target)
    if patch['expected_version'] != snapshot['version']:
        raise MemberCardError('member_settings_conflict', 409, fields={'work_settings': 'version_conflict'})
    policies = policy_values(workflow)
    original = (policies.get('members') or {}).get(str(target['telegram_id']), {})
    updated = dict(original)
    try:
        for key, value in patch['changes'].items():
            if key in SETTING_FLAGS:
                if value is None:
                    updated.pop(key, None)
                elif type(value) is bool:
                    updated[key] = value
                else:
                    raise ValueError('invalid flag')
            elif key == 'hidden_module_pages':
                pages = validate_hidden_module_pages(value)
                if pages:
                    updated[key] = pages
                else:
                    updated.pop(key, None)
            elif key == 'notifications':
                validate_notification_preferences(value)
                if set(value) - NOTIFICATION_KEYS:
                    raise ValueError('notification scope')
                # The patch contains only changed channels; preserve hidden or
                # unsupported event preferences, including integration alerts.
                notifications = {k: dict(v) for k, v in (original.get(key) or {}).items()}
                for event, channels in value.items():
                    notifications[event] = {**notifications.get(event, {}), **channels}
                updated[key] = notifications
    except (TypeError, ValueError):
        raise MemberCardError('member_card_invalid', fields={'work_settings': 'invalid'}) from None
    cur.execute('''UPDATE saas_tenant_workflow_policies
        SET value=jsonb_set(value,ARRAY[%s::text],%s::jsonb,TRUE),updated_by=%s,updated_at=now()
        WHERE tenant_id=%s::uuid AND policy_key='members' ''',
        (str(target['telegram_id']), _json(updated), int(owner_id), tenant_id))
