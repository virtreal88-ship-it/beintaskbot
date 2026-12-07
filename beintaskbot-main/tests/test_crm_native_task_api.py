"""Native task API access and assignment checks."""
import asyncio,os,unittest
from types import SimpleNamespace
from unittest import mock
import tenant_crm_native_task_api as api

class ApiTests(unittest.TestCase):
    def request(self,method='GET',body=None,id=''):
        async def json():return body or {}
        return SimpleNamespace(method=method,match_info={'id':id} if id else {},query={},content_type='application/json',headers={'Origin':'https://crm.test'},json=json)
    def test_assignee_picker_respects_view_scope_and_separate_write_grant(self):
        from tenant_crm_native_tasks import task_assignee_scope, task_can_assign_others
        for role, scope, assign, expected, can_assign in (
            ('operator', None, False, 'self', False),
            ('operator', 'self', True, 'self', False),
            ('operator', 'all', False, 'tenant', False),
            ('operator', 'all', True, 'tenant', True),
            ('admin', 'self', True, 'self', False),
            ('owner', None, False, 'tenant', True),
        ):
            with self.subTest(role=role, scope=scope, assign=assign), mock.patch.dict(os.environ, {'TENANT_SCOPED_ACCESS_ENABLED':'1'}):
                settings={'access_scopes':{'tasks':{'view':scope}}} if scope else {}
                profile={'telegram_id':1,'role':role,'active':True,
                         'permissions':['tasks:view']+(['tasks:assign'] if assign else []),
                         'modules':{'tasks':True},'workflow':{'policies':{'members':{'1':settings}}}}
                policy=api.TenantPolicy(profile)
                self.assertEqual(task_assignee_scope(policy), expected)
                self.assertEqual(task_can_assign_others(policy), can_assign)

    def test_requires_task_permission(self):
        h=api.handler(lambda _:None,'https://crm.test',mock.MagicMock())
        self.assertEqual(asyncio.run(h(self.request())).status,403)
    def test_worker_cannot_assign_others_or_bypass_approval(self):
        profile={'tenant_id':'t','telegram_id':1,'role':'worker','active':True,'modules':{'tasks':True},'permissions':['tasks']}
        h=api.handler(lambda _:profile,'https://crm.test',mock.MagicMock())
        r=asyncio.run(h(self.request('POST',{'deal_id':'x','text':'Do','responsible_id':2,'request_id':'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'})))
        self.assertEqual(r.status,403)
    def test_native_view_override_without_stored_grants_can_read_but_not_create(self):
        profile={'tenant_id':'t','telegram_id':1,'role':'worker','active':True,
            'modules':{'tasks':False},'permissions':[],
            'workflow':{'policies':{'members':{'1':{'native_crm_actions':{'tasks':{'view':True}}}}}}}
        h=api.handler(lambda _:profile,'https://crm.test',mock.MagicMock())
        with mock.patch.object(api,'list_tasks',return_value=[]) as listing:
            response=asyncio.run(h(self.request()))
        self.assertEqual(response.status,200)
        listing.assert_called_once()
        self.assertFalse(api.TenantPolicy(profile).allows('tasks'), 'Native override must not enable Kommo module')
        with mock.patch.object(api,'create_task') as create:
            response=asyncio.run(h(self.request('POST',{'text':'No create grant'})))
        self.assertEqual(response.status,403)
        create.assert_not_called()
        profile['active']=False
        with mock.patch.object(api,'list_tasks') as listing:
            response=asyncio.run(h(self.request()))
        self.assertEqual(response.status,403)
        listing.assert_not_called()

    def test_native_create_override_does_not_require_view_or_bare_grant(self):
        profile={'tenant_id':'t','telegram_id':1,'role':'admin','active':True,
            'modules':{'tasks':False},'permissions':[],
            'workflow':{'policies':{'members':{'1':{'native_crm_actions':{'tasks':{'create':True}}}}}}}
        h=api.handler(lambda _:profile,'https://crm.test',mock.MagicMock())
        with mock.patch.object(api,'create_task',return_value={'id':'task'}) as create:
            response=asyncio.run(h(self.request('POST',{'deal_id':'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
                'text':'Do','responsible_id':1,'request_id':'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'})))
        self.assertEqual(response.status,200)
        self.assertEqual(create.call_count,1)
        with mock.patch.object(api,'list_tasks') as listing:
            response=asyncio.run(h(self.request()))
        self.assertEqual(response.status,403)
        listing.assert_not_called()

    def test_privileged_native_create_is_idempotency_keyed(self):
        profile={'tenant_id':'t','telegram_id':1,'role':'owner'}
        h=api.handler(lambda _:profile,'https://crm.test',mock.MagicMock())
        with mock.patch.object(api,'create_task',return_value={'id':'task'}) as create:
            r=asyncio.run(h(self.request('POST',{'deal_id':'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','text':'Do','responsible_id':1,'request_id':'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'})))
        self.assertEqual(r.status,200);self.assertEqual(create.call_args.kwargs['idempotency_key'],'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb')

    def test_create_accepts_contact_id_or_no_contact_not_arbitrary_number(self):
        profile={'tenant_id':'t','telegram_id':1,'role':'owner'}
        h=api.handler(lambda _:profile,'https://crm.test',mock.MagicMock())
        contact='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
        payload={'text':'Call customer','responsible_id':1}
        with mock.patch.object(api,'create_task',return_value={'id':'task'}) as create:
            for extra in ({'customer_phone':'+994509123456'},
                          {'customer_contact_id':contact,'customer_phone':'+994509123456'}):
                response=asyncio.run(h(self.request('POST',{**payload,**extra})))
                self.assertEqual(response.status,400)
            create.assert_not_called()
            for extra,expected in (({},None),({'customer_contact_id':contact},contact)):
                response=asyncio.run(h(self.request('POST',{**payload,**extra})))
                self.assertEqual(response.status,200)
                self.assertEqual(create.call_args.kwargs['customer_contact_id'],expected)
                self.assertNotIn('customer_phone',create.call_args.kwargs)

    def test_customer_search_name_and_local_phone_use_bounded_parameters(self):
        from tenant_crm_native_tasks import NativeTaskAccessError, _task_customer_search
        predicate,args=_task_customer_search('Orlov Al')
        self.assertEqual(predicate.count('c.display_name ILIKE'),2)
        self.assertIn(' AND ',predicate)
        self.assertNotIn('Orlov',predicate)
        self.assertEqual(args,['%Orlov%','%Al%'])
        self.assertEqual(_task_customer_search('Əli_%')[1],[r'%Əli\_\%%'])
        predicate,args=_task_customer_search('050 123 45 67')
        self.assertIn('c.phone',predicate)
        self.assertIn('= ANY(%s)',predicate)
        self.assertEqual(args,[['994501234567','0501234567','501234567']])
        partial, partial_args=_task_customer_search('050 123')
        self.assertIn('LIKE ANY(%s)',partial)
        self.assertEqual(partial_args,[['%050123%','%99450123%']])
        for value in ('A','123','%_','A'*101,'word '*6):
            with self.assertRaises(NativeTaskAccessError):
                _task_customer_search(value)

if __name__=='__main__':unittest.main()
