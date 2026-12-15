import unittest
from unittest.mock import Mock

from tenant_crm_native_access import CRMAccessError
from tenant_crm_phone_identity import lock_phone_identity, phone_variants, require_phone_available


class ContactPhoneIdentityTests(unittest.TestCase):
    def test_common_auditable_forms_are_equal(self):
        base = phone_variants('+994 50 555 01 23')
        for shown in ('00994505550123', '994505550123', '(050) 555-01-23', '50 555 01 23'):
            self.assertEqual(phone_variants(shown), base)
        self.assertNotEqual(phone_variants('+90 505 550 12 30'), base)
        self.assertEqual(phone_variants(''), ())
        self.assertEqual(phone_variants('not a phone'), ())

    def test_lock_scope_and_duplicate_error_are_safe(self):
        cur = Mock()
        variants = lock_phone_identity(cur, 'tenant-a', '050 555 01 23')
        self.assertEqual(cur.execute.call_args.args[1], ('tenant-a:wa:994505550123',))
        cur.fetchone.return_value = {'used': True}
        with self.assertRaises(CRMAccessError) as error:
            require_phone_available(cur, 'tenant-a', variants, 'self-id')
        self.assertEqual((error.exception.code, error.exception.status), ('duplicate_contact_phone', 409))
        self.assertEqual(cur.execute.call_args.args[1][:2], ('tenant-a', 'self-id'))
        self.assertIn("i.identity_type='whatsapp_phone'", cur.execute.call_args.args[0])
        self.assertIn('archived_at IS NULL', cur.execute.call_args.args[0])
        cur.fetchone.return_value = {'used': False}
        require_phone_available(cur, 'tenant-b', variants)
