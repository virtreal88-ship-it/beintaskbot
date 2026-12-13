import unittest
from unittest.mock import patch
from moderation_demo import DemoConfig
from tenant_linear_policy import TenantLinearError
from tenant_shared_integration_access import principal


class ReviewKommoReadTests(unittest.TestCase):
    def test_review_identity_is_limited_to_its_workspace_and_kommo_read(self):
        cfg = DemoConfig('00000000-0000-4000-8000-000000000001', 'review', '', 0)
        profile = dict(tenant_id=cfg.tenant_id, telegram_id=cfg.user_id, role='owner',
                       active=True, company_owner_id=cfg.user_id, onboarding={'moderation_demo': True})
        with patch('moderation_demo.config', return_value=cfg):
            self.assertEqual(principal(profile, 'kommo', 'view'), (cfg.tenant_id, cfg.user_id))
            for changes, provider, action in [
                ({}, 'kommo', 'update'), ({}, 'linear', 'view'), ({}, 'kommo_manual', 'view'),
                ({'tenant_id': '00000000-0000-4000-8000-000000000002'}, 'kommo', 'view'),
                ({'role': 'employee'}, 'kommo', 'view'), ({'active': False}, 'kommo', 'view'),
                ({'onboarding': {}}, 'kommo', 'view'), ({'telegram_id': -1}, 'kommo', 'view')
            ]:
                with self.subTest(changes=changes, provider=provider, action=action):
                    with self.assertRaises(TenantLinearError):
                        principal({**profile, **changes}, provider, action)
        with patch('moderation_demo.config', return_value=None), self.assertRaises(TenantLinearError):
            principal(profile, 'kommo', 'view')
