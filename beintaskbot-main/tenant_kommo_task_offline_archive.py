"""Recoverable CRM-only archive for a proved retained Kommo task."""
import re

TABLE = 'saas_crm_kommo_task_archives'


def migrate(cur):
    cur.execute(f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        account_id TEXT NOT NULL,
        external_id BIGINT NOT NULL CHECK (external_id > 0),
        connection_generation TEXT NOT NULL,
        source_revision TEXT NOT NULL,
        request_revision TEXT NOT NULL,
        archived_by BIGINT NOT NULL,
        archived_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY (tenant_id,external_id,account_id)
    )""")


def ready(cur):
    cur.execute('SELECT to_regclass(%s) IS NOT NULL AS available', (TABLE,))
    return bool(cur.fetchone()['available'])


def visible_sql(alias='saas_crm_tasks'):
    """Pre-pagination scope; hide tombstones through reimport/reconnect, never native rows.

    A different account can reuse a numeric ID. Only a provider observation explicitly
    attributing the cached task to that other account permits its ordinary visibility.
    Until provenance exists, fail closed on the archived ID.
    """
    if not alias.isidentifier():
        raise ValueError('invalid_task_alias')
    return f"""NOT EXISTS (
        SELECT 1 FROM {TABLE} arch
        WHERE arch.tenant_id={alias}.tenant_id AND arch.external_id={alias}.kommo_task_id
        AND NOT EXISTS (SELECT 1 FROM saas_crm_board_provenance prov
          WHERE prov.tenant_id=arch.tenant_id AND prov.resource='tasks'
            AND prov.external_id=arch.external_id AND prov.account_id<>arch.account_id)
    )"""


def _allowed(cur, profile, row, binding, *, action='delete'):
    from tenant_kommo_board_provenance import revisions
    from tenant_kommo_task_offline import _task_scope
    from tenant_policy import TenantPolicy, positive_id

    policy = TenantPolicy(profile)
    tenant = binding.tenant_id
    if (profile.get('active') is not True or not policy.kommo_task_access()
            or not _task_scope(policy, 'view', tenant) or not _task_scope(policy, action, tenant)):
        return False
    if policy.privileged:
        return True  # Entry point still checks ordinary task visibility incl archived parent.
    scope = policy.kommo_task_scope()
    raw = row.get('raw') or {}
    if (scope.get('marker') and scope['marker'] in str(raw.get('text') or '')
            or scope.get('kommo_user_id') and positive_id(raw.get('created_by')) == scope['kommo_user_id']):
        return True
    lead = row.get('kommo_lead_id')
    entity_id = raw.get('entity_id')
    # A cached foreign key alone is not an authority proof. The exact observed
    # provider snapshot must agree before following a pipeline-based grant.
    if (not lead or raw.get('entity_type') not in ('leads', 2, '2') or type(entity_id) not in (int, str)
            or not re.fullmatch(r'[1-9][0-9]{0,18}', str(entity_id)) or int(entity_id) != int(lead)):
        return False
    cur.execute("""SELECT tenant_id,kommo_lead_id,pipeline_id,status_id,raw FROM saas_crm_deals
      WHERE tenant_id=%s::uuid AND kommo_lead_id=%s AND deleted_at IS NULL""", (tenant, int(lead)))
    deal = cur.fetchone()
    if not (deal and isinstance(deal.get('raw'), dict) and deal['raw'].get('source') != 'connect'
            and policy.can_access_kommo_deal(deal)):
        return False
    proof = revisions(cur, tenant, 'leads', [lead], binding, {str(lead):deal['raw']}).get(str(lead))
    if not proof:
        return False
    from tenant_kommo_local_deal import project
    from tenant_kommo_local_state import read
    return policy.can_access_kommo_deal(project(deal, read(cur,binding,'leads',int(lead)), proof))


def archive_revision(cur, profile, row, info):
    """Call only for an ordinarily visible Kommo task detail while disconnected."""
    if not info:
        return None
    binding, proof, overlay, _can_edit = info
    if not ready(cur) or not _allowed(cur, profile, row, binding):
        return None
    from tenant_kommo_board_provenance import digest

    return digest(['retained-kommo-task-archive-v1', vars(binding), str(row['kommo_task_id']),
                   proof, str(row.get('kommo_lead_id') or ''), bool(row['completed'] or overlay.get('completed')),
                   overlay, str(profile['telegram_id'])])


def _normalize(body):
    from tenant_task_flow import TaskFlowError, _positive

    if (not isinstance(body, dict) or set(body) != {'task_id','expected_revision'}
            or not isinstance(body['task_id'], str) or not isinstance(body['expected_revision'], str)
            or not re.fullmatch('[a-f0-9]{64}',body['expected_revision'])):
        raise TaskFlowError('board_invalid_request')
    ident = _positive(body['task_id'])
    if int(ident) >= 2**63:
        raise TaskFlowError('board_invalid_request')
    return ident, body['expected_revision']


def archive(profile, body):
    from tenant_crm_relation_identity import kommo_connected
    from tenant_kommo_board_provenance import require
    from tenant_kommo_local_state import audit, enabled
    from tenant_kommo_task_offline import lookup
    from tenant_task_flow import TaskFlowError, _attempt, _rows

    ident, expected = _normalize(body)

    def operation(cur, member, _profiles):
        tenant, actor = str(member['tenant_id']), int(member['telegram_id'])
        if not enabled(tenant) or kommo_connected(cur, tenant) or not ready(cur):
            raise TaskFlowError('board_source_sync_required',409)
        cur.execute("""SELECT kommo_task_id,kommo_lead_id,raw,completed FROM saas_crm_tasks
          WHERE tenant_id=%s::uuid AND kommo_task_id=%s FOR UPDATE""",(tenant,int(ident)))
        raw = cur.fetchone()
        info = lookup(cur,member,[raw],known_offline=True).get(ident) if raw else None
        if not info or not _allowed(cur,member,raw,info[0]):
            raise TaskFlowError('task_forbidden',403)
        binding, source_proof, _overlay, _can_edit = info
        require(cur,binding,'tasks',ident,source_proof)
        done = {'task_id':ident,'archived':True,'local_only':True}
        cur.execute(f"""SELECT archived_by,request_revision FROM {TABLE}
          WHERE tenant_id=%s::uuid AND external_id=%s AND account_id=%s FOR UPDATE""",
          (tenant,int(ident),binding.account_id))
        if (existing := cur.fetchone()):
            if existing['archived_by'] == actor and existing['request_revision'] == expected:
                return done
            raise TaskFlowError('task_forbidden',403)
        if not _rows(cur,member,'kommo',task_id=ident):
            raise TaskFlowError('task_forbidden',403)
        if archive_revision(cur,member,raw,info) != expected:
            raise TaskFlowError('board_conflict',409)
        cur.execute(f"""INSERT INTO {TABLE}
            (tenant_id,account_id,external_id,connection_generation,source_revision,request_revision,archived_by)
          VALUES (%s::uuid,%s,%s,%s,%s,%s,%s)""",
          (tenant,binding.account_id,int(ident),binding.connection_generation,source_proof,expected,actor))
        audit(cur,binding,actor,'kommo_task_archived_local','kommo_task',int(ident),
              {'account_id':binding.account_id,'connection_generation':binding.connection_generation})
        return done

    return _attempt(profile,operation,lock_binding=True)
