"""Targeted native contact CRUD tests; no production or Kommo calls."""
import unittest
from unittest import mock
import tenant_crm_native_contacts as contacts


class NativeContactsTests(unittest.TestCase):
    def test_validation_rejects_empty_and_invalid_ids(self):
        with self.assertRaises(ValueError):
            contacts._fields('  ')
        with self.assertRaises(ValueError):
            contacts._valid_id('123')
        self.assertEqual(contacts._fields(' A ', ' 123 ', ' a@b.test '),
                         ('A', '123', 'a@b.test'))

    def test_legacy_contact_editor_can_link_only_a_visible_company(self):
        contact_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
        company_id='bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
        connection=mock.MagicMock()
        cursor=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value={'id':company_id}
        with mock.patch.object(contacts,'_connect',return_value=connection), \
             mock.patch.object(contacts,'_ensure_schema'), \
             mock.patch.object(contacts,'scoped_access_enabled',return_value=False), \
             mock.patch.object(contacts,'current_access',return_value={'permissions':['customers']}) as access, \
             mock.patch.object(contacts,'locked_resource',return_value={'id':contact_id}), \
             mock.patch.object(contacts,'scoped_sql',return_value=('c.responsible_id=%s',[42])) as scope, \
             mock.patch.object(contacts,'require_local_relation') as guard:
            receipt=contacts.set_contact_company_link('tenant-a',contact_id,company_id,actor_id=42)
            self.assertTrue(receipt['linked'])
            access.assert_called_once_with(cursor,'tenant-a',42,'customers','update')
            scope.assert_called_once_with({'permissions':['customers']},'companies','view','c')
            guard.assert_called_once_with(cursor,'tenant-a','contact')
            self.assertIn('c.responsible_id=%s',cursor.execute.call_args_list[0].args[0])
            self.assertIn('UPDATE saas_crm_native_contacts',cursor.execute.call_args_list[1].args[0])
            cursor.reset_mock()
            cursor.fetchone.return_value=None
            self.assertIsNone(contacts.set_contact_company_link('tenant-a',contact_id,company_id,actor_id=42))
            self.assertEqual(cursor.execute.call_count,1)

    def test_create_is_tenant_scoped_and_idempotent(self):
        connection = mock.MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {'id': 'uuid', 'display_name': 'A', 'phone': '', 'email': ''}
        with mock.patch.object(contacts, '_connect', return_value=connection), \
             mock.patch.object(contacts, '_ensure_schema'):
            row = contacts.create_contact('tenant-1', 'A',
                contact_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
        self.assertEqual(row['display_name'], 'A')
        sql, args = cursor.execute.call_args.args
        self.assertIn('ON CONFLICT (id) DO NOTHING', sql)
        self.assertEqual(args[1], 'tenant-1')
        connection.__enter__.return_value.commit.assert_called_once()

    def test_update_archive_and_read_are_tenant_scoped(self):
        connection = mock.MagicMock()
        cursor = connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        with mock.patch.object(contacts, '_connect', return_value=connection), \
             mock.patch.object(contacts, '_ensure_schema'):
            ident = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
            contacts.update_contact('tenant-1', ident, 'B')
            sql, args = cursor.execute.call_args.args
            self.assertIn('tenant_id=%s::uuid', sql)
            self.assertEqual(args[3], 'tenant-1')
            contacts.archive_contact('tenant-1', ident)
            sql, args = cursor.execute.call_args.args
            self.assertIn('archived_at=now()', sql)
            self.assertEqual(args[0], 'tenant-1')
            contacts.get_contact('tenant-1', ident)
            sql, args = cursor.execute.call_args.args
            self.assertIn('archived_at IS NULL', sql)
            self.assertEqual(args[0], 'tenant-1')


if __name__ == '__main__':
    unittest.main()
