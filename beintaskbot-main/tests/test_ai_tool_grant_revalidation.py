"""Verify task approvals retain their original authority until commit."""
import pytest
from uuid import uuid4

import tenant_ai_crm_tool_runtime as runtime
import tenant_ai_tool_grants as tools
from tenant_linear_policy import TenantLinearError
from test_tenant_support_inbox import database, db
from test_internal_ai_tools import (
    AGENT, PROFILE, REQUEST_ROUTE, grant, schedule, task_count, workspace,
    live, A, ROUTE, tasks,
)


def pending_task(workspace):
    grant()
    schedule(workspace)
    live.tick()
    return live.execute(PROFILE, {**REQUEST_ROUTE, 'action':'list'})['sequences'][0]['operation_id']


def test_revoked_tool_grant_cannot_be_approved(workspace):
    operation = pending_task(workspace)
    tools.settings(PROFILE, AGENT, {'expected_version':1,'grants':{'task.create':'denied'}})
    with pytest.raises(TenantLinearError, match='ai_follow_up') as error:
        runtime.resolve(PROFILE, operation, {'decision':'approve'})
    assert error.value.status==403
    assert task_count(workspace) == 0
    assert runtime.resolve(PROFILE,operation,{'decision':'approve'})=={
        'state':'cancelled','result':{'reason':'permission_or_context_changed'}}


def test_deactivated_employee_cannot_approve_a_pending_task(workspace):
    operation = pending_task(workspace)
    workspace.execute('UPDATE saas_tenant_members SET active=FALSE WHERE tenant_id=%s AND telegram_id=11', (A,))
    workspace.commit()
    with pytest.raises(TenantLinearError):
        runtime.resolve(PROFILE, operation, {'decision':'approve'})
    assert task_count(workspace) == 0


def test_existing_unfinished_task_is_checked_before_follow_up_approval(workspace):
    tasks.create_task(A, None, 'Review the connection', 11, created_by=11, actor_id=11,
                      idempotency_key=str(uuid4()), origin=ROUTE)
    operation = pending_task(workspace)
    with pytest.raises(TenantLinearError, match='ai_tool_existing_task'):
        runtime.resolve(PROFILE, operation, {'decision':'approve'})
    assert task_count(workspace) == 1


def test_unrelated_standalone_task_does_not_block_follow_up(workspace):
    tasks.create_task(A, None, 'Review the connection', 11, created_by=11, actor_id=11,
                      idempotency_key=str(uuid4()), origin=None)
    operation = pending_task(workspace)
    result = runtime.resolve(PROFILE, operation, {'decision':'approve'})
    assert result['state'] == 'applied'
    assert task_count(workspace) == 2


def test_completed_task_does_not_block_follow_up(workspace):
    previous=tasks.create_task(A, None, 'Review the connection', 11, created_by=11, actor_id=11,
                      idempotency_key=str(uuid4()), origin=ROUTE)
    workspace.execute("UPDATE saas_crm_native_tasks SET status='completed' WHERE id=%s",(previous['id'],))
    workspace.commit()
    operation = pending_task(workspace)
    result = runtime.resolve(PROFILE, operation, {'decision':'approve'})
    assert result['state'] == 'applied'
    assert task_count(workspace) == 2

