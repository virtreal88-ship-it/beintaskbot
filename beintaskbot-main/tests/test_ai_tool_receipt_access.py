"""Permissions remain required when replaying a resolved tool request."""
import pytest
import tenant_ai_crm_tool_runtime as runtime
from tenant_linear_policy import TenantLinearError
from test_internal_ai_tools import A, PROFILE, workspace
from test_tenant_support_inbox import database, db
from test_ai_tool_grant_revalidation import pending_task


def test_deactivated_employee_cannot_retrieve_a_prior_receipt(workspace):
    operation=pending_task(workspace)
    applied=runtime.resolve(PROFILE,operation,{'decision':'approve'})
    assert applied['result']['task_id']
    workspace.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11',(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE,operation,{'decision':'approve'})



def test_deactivated_employee_cannot_cancel_a_pending_operation(workspace):
    operation=pending_task(workspace)
    workspace.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11',(A,))
    workspace.commit()
    with pytest.raises(TenantLinearError,match='ai_tool_operation_unavailable'):
        runtime.resolve(PROFILE,operation,{'decision':'cancel'})
    assert workspace.execute('SELECT state FROM saas_ai_tool_operations WHERE id=%s',(operation,))[0]['state']=='pending'
