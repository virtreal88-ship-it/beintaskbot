"""Native deal safety tests; no database/provider access."""
import unittest
from unittest import mock
import tenant_crm_native_deals as deals


class NativeDealTests(unittest.TestCase):
    def _write_call(self, cur, column):
        updates = [call.args for call in cur.execute.call_args_list
                   if f'UPDATE saas_crm_native_deals SET {column}' in call.args[0]]
        self.assertEqual(len(updates), 1)
        return updates[0]

    @staticmethod
    def _update_rows(cur, ident, pipeline, stage, title):
        cur.fetchone.side_effect = [
            {'pipeline_id': pipeline, 'stage_id': stage, 'responsible_id': None},
            {'id': ident, 'title': title, 'pipeline_id': pipeline, 'stage_id': stage,
             'contact_id': None, 'responsible_id': None, 'channel_id': None,
             'conversation_id': '', 'description': '', 'closure_outcome': None, 'closed_at': None},
            {'id': ident},
        ]

    def test_fields_validate_identifiers_and_conversation_pair(self):
        with self.assertRaises(ValueError): deals._fields('', 'p', 's')
        with self.assertRaises(ValueError): deals._fields('Deal', 'p', 's', channel_id='bad')
        values=deals._fields(' Deal ','pipe','stage',contact_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',responsible_id='7')
        self.assertEqual(values[:3],('Deal','pipe','stage'))
        self.assertEqual(values[4],7)

    def test_create_validates_tenant_relations_before_insert(self):
        connection=mock.MagicMock(); cur=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        cur.fetchone.side_effect=[{'ok':1},None]
        with mock.patch.object(deals,'_connect',return_value=connection),mock.patch.object(deals,'_ensure_schema'):
            with self.assertRaisesRegex(ValueError,'contact unavailable'):
                deals.create_deal('tenant-a','Deal','pipe','stage',contact_id='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
        self.assertEqual(cur.execute.call_count,2)
        self.assertNotIn('INSERT INTO saas_crm_native_deals',cur.execute.call_args.args[0])

    def test_client_details_update_only_the_deal_and_validate_phone(self):
        connection=mock.MagicMock()
        cur=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        ident='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
        self._update_rows(cur, ident, 'pipe', 'stage', 'Deal')
        with mock.patch.object(deals,'_connect',return_value=connection), mock.patch.object(deals,'_ensure_schema'), mock.patch.object(deals,'_related'):
            deals.update_deal('tenant-a',ident,'Deal','pipe','stage',
                              client_name_override=' Müştəri ',client_phone_override='+994 50 000 00 10')
            sql,args=self._write_call(cur,'title=')
            self.assertIn('UPDATE saas_crm_native_deals',sql)
            self.assertNotIn('dialog_phone=',sql)
            self.assertEqual(args[-5:],('Müştəri','+994 50 000 00 10',None,'tenant-a',ident))
            with self.assertRaisesRegex(ValueError,'invalid client phone'):
                deals.update_deal('tenant-a',ident,'Deal','pipe','stage',client_phone_override='sms:123')
            self.assertEqual(deals._client_override('',phone=True),'')
            self.assertIsNone(deals._client_override(None))

    def test_update_and_archive_are_tenant_scoped(self):
        connection=mock.MagicMock(); cur=connection.__enter__.return_value.cursor.return_value.__enter__.return_value
        self._update_rows(cur, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'p', 's', 'D')
        with mock.patch.object(deals,'_connect',return_value=connection),mock.patch.object(deals,'_ensure_schema'),mock.patch.object(deals,'_related'):
            deals.update_deal('tenant-a','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','D','p','s')
            sql,args=self._write_call(cur,'title=')
            self.assertIn('tenant_id=%s::uuid',sql); self.assertEqual(args[-2:][0],'tenant-a')
            deals.archive_deal('tenant-a','aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa')
            sql,args=self._write_call(cur,'archived_at=now()')
            self.assertIn('archived_at=now()',sql); self.assertEqual(args[0],'tenant-a')


if __name__=='__main__': unittest.main()
