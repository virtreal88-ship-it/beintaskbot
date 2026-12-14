import copy
import unittest
from unittest.mock import patch
from tenant_member_access import access_snapshot, apply_access_patch

from tenant_hot_order_policy import HotOrderPolicy
from tenant_policy import TenantPolicy, validate_workflow_patch


def person(role='master'):
    return {'tenant_id':'company-a','telegram_id':20,'role':role,'active':True,
            'permissions':['hot_orders'],'modules':{'hot_orders':True},
            'workflow':{'policies':{'hot_orders':{'services':[
                {'id':'repair','name':'Təmir','active':True},{'id':'old','name':'Köhnə','active':False}]},
                'members':{'20':{'native_crm_actions':{'hot_orders':{'view':True,'update':True}}}}}}}


def order(**updates):
    return {'tenant_id':'company-a','status':'open','service_id':'repair','created_by':21,**updates}


class HotOrderPolicyTests(unittest.TestCase):
    def policy(self, profile=None):
        return HotOrderPolicy(TenantPolicy(profile or person()))

    def test_employee_crud_grants_are_independent_of_old_permissions(self):
        p=person('operator')
        employee=p['workflow']['policies']['members']['20']
        employee.update(hot_order_create=True, hot_order_claim=False, hot_order_services=[])
        self.assertFalse(self.policy(p).allowed('create'))
        self.assertTrue(self.policy(p).can_claim(order(service_id='old')))
        self.assertFalse(self.policy(p).can_delete(order()))
        employee.update(apply_access_patch(p, {'actions':{'hot_orders':{'create':True,'delete':True,'update':False}}}))
        self.assertTrue(self.policy(p).allowed('create'))
        self.assertTrue(self.policy(p).can_delete(order()))
        self.assertFalse(self.policy(p).can_claim(order()))

    @patch.dict('os.environ', {'TENANT_SCOPED_ACCESS_ENABLED':'1'})
    def test_orders_use_matrix_and_only_tenant_wide_scopes(self):
        p=person('worker')
        employee=p['workflow']['policies']['members']['20']
        settings=access_snapshot(p)
        self.assertEqual(settings['scope_catalog']['hot_orders'], ['view','create','update','delete'])
        self.assertEqual(settings['action_scope_levels']['hot_orders']['update'], ['none','all'])
        employee.update(apply_access_patch(p, {'scopes':{'hot_orders':{'view':'none','delete':'all'}}}))
        self.assertFalse(access_snapshot(p)['pages']['hot_orders'])
        self.assertFalse(self.policy(p).can_view(order(created_by=20)))
        self.assertTrue(self.policy(p).can_delete(order()))

    def test_inactive_and_legacy_only_members_do_not_gain_access(self):
        p=person('admin')
        p['workflow']['policies']['members'].clear()
        self.assertFalse(self.policy(p).can_view(order()))
        p=person();p['active']=False
        self.assertFalse(self.policy(p).can_claim(order()))
        self.assertEqual(self.policy(p).capabilities()['services'], [])

    def test_cross_company_access_denied_even_to_owner(self):
        for role in ('master','owner','admin'):
            policy=self.policy(person(role));foreign=order(tenant_id='company-b',created_by=20,claimed_by=20)
            self.assertFalse(policy.can_view(foreign));self.assertFalse(policy.can_edit(foreign))
            self.assertFalse(policy.can_claim(foreign))

    def test_claimed_order_can_be_edited_but_not_claimed_again(self):
        for role in ('master','owner','admin'):
            policy=self.policy(person(role));accepted=order(status='claimed',created_by=20,claimed_by=20)
            self.assertTrue(policy.can_view(accepted));self.assertTrue(policy.can_edit(accepted))
            self.assertFalse(policy.can_claim(accepted))

    def test_capabilities_enable_api_and_are_fresh(self):
        p=person();before=copy.deepcopy(p);cap=self.policy(p).capabilities()
        self.assertFalse(cap['settings_only']);self.assertTrue(cap['api_available']);self.assertEqual([row['id'] for row in cap['services']],['repair'])
        cap['services'][0]['name']='Changed';self.assertEqual(p,before)

    def test_validation_rejects_bad_rules_and_references(self):
        invalid=[{'hot_orders':{'services':[{'id':'x','name':''}]}},
                 {'hot_orders':{'services':[{'id':'x','name':'A'},{'id':'x','name':'B'}]}},
                 {'hot_orders':{'completion_requires_admin':'true'}}]
        for rules in invalid:
            with self.subTest(rules=rules),self.assertRaises(ValueError):validate_workflow_patch([],[],rules)
        validate_workflow_patch([],[],person()['workflow']['policies'])

    def test_existing_workflow_without_new_fields_remains_valid(self):
        validate_workflow_patch([],[],{'hot_orders':{'existing_custom_key':42},'members':{'20':{}}})
