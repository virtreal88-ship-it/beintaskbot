"""Tenant-owned grants for the universal CRM tools catalog."""
from tenant_ai_agents_store import _audit, _authorize
from tenant_ai_tools_catalog import catalog
from tenant_linear_policy import TenantLinearError, identifier
from tenant_platform import _connect, _json


# Expose only implemented adapters. Do not let a catalog entry grant access.
_MODES = {'task.create': ('denied', 'approval')}


def provision_schema(cur):
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_tool_grants (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, version INTEGER NOT NULL DEFAULT 1,
      grants JSONB NOT NULL, updated_by BIGINT NOT NULL,
      PRIMARY KEY (tenant_id,agent_id),
      FOREIGN KEY (tenant_id,agent_id) REFERENCES saas_ai_agents(tenant_id,id) ON DELETE CASCADE)''')
    cur.execute('''CREATE TABLE IF NOT EXISTS saas_ai_tool_operations (
      tenant_id UUID NOT NULL, agent_id UUID NOT NULL, id UUID NOT NULL,
      operation_key TEXT NOT NULL, tool_id TEXT NOT NULL, actor_id BIGINT NOT NULL,
      state TEXT NOT NULL CHECK(state IN ('pending','applied','cancelled')),
      context JSONB NOT NULL, arguments JSONB NOT NULL, result JSONB,
      expires_at TIMESTAMPTZ NOT NULL, resolved_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id,id), UNIQUE (tenant_id,agent_id,operation_key),
      FOREIGN KEY (tenant_id,agent_id) REFERENCES saas_ai_agents(tenant_id,id) ON DELETE CASCADE)''')
    cur.execute('ALTER TABLE saas_ai_tool_operations ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ')
    cur.execute('''CREATE INDEX IF NOT EXISTS saas_ai_tool_operations_actor_idx
      ON saas_ai_tool_operations (tenant_id,agent_id,actor_id,created_at DESC)''')
    cur.execute('''CREATE INDEX IF NOT EXISTS saas_ai_tool_operations_source_idx
      ON saas_ai_tool_operations (tenant_id,agent_id,(context->>'trigger_id'),(context->>'conversation_id'))
      WHERE state IN ('pending','applied')''')


def validate_grants(value):
    if not isinstance(value, dict) or any(
        tool not in _MODES or not isinstance(mode,str) or mode not in _MODES[tool]
        for tool,mode in value.items()
    ):
        raise TenantLinearError('ai_tool_invalid_grant',400)
    return {tool:value.get(tool,'denied') for tool in _MODES}


def _read_grants(cur, tenant, agent):
    cur.execute('SELECT version,grants FROM saas_ai_tool_grants WHERE tenant_id=%s AND agent_id=%s', (tenant,agent))
    row = cur.fetchone()
    return dict(row) if row else {'version':0,'grants':{}}


def require_task_grant(cur,tenant,agent):
    if _read_grants(cur,tenant,agent)['grants'].get('task.create')!='approval':
        raise TenantLinearError('ai_tool_task_grant_required',409)


def _read_operations(cur, tenant, agent, actor):
    cur.execute("""SELECT id,tool_id,state,arguments,result,created_at,expires_at
      FROM saas_ai_tool_operations WHERE tenant_id=%s AND agent_id=%s AND actor_id=%s
      AND (state <> 'pending' OR expires_at > now())
      ORDER BY (state='pending') DESC,created_at DESC,id LIMIT 25""", (tenant,agent,actor))
    return [dict(row) for row in cur.fetchall()]


def settings(profile, agent_id, data=None):
    """Saving CRM capabilities is a shared admin operation, not an agent document grant."""
    agent = identifier(agent_id)
    with _connect() as conn, conn.cursor() as cur:
        tenant,actor = _authorize(cur,profile)
        cur.execute("""SELECT role FROM saas_ai_agents WHERE tenant_id=%s AND id=%s AND archived_at IS NULL
                       """ + (' FOR UPDATE' if data is not None else ' FOR SHARE'), (tenant,agent))
        row = cur.fetchone()
        if not row:
            raise TenantLinearError('ai_tool_agent_unavailable',404)
        if row['role']!='primary':
            return {'available':False,'catalog':[],'grants':{},'version':0,'operations':[]}
        previous = _read_grants(cur,tenant,agent)
        if data is not None:
            if (set(data)!={'expected_version','grants'} or type(data['expected_version']) is not int
                    or data['expected_version']<0):
                raise TenantLinearError('ai_tool_invalid_grant',400)
            grants = validate_grants(data['grants'])
            version = data['expected_version']
            if previous['version']!=version and not (
                previous['version']==version+1 and grants==previous['grants']
            ):
                raise TenantLinearError('ai_tool_grants_changed',409)
            if previous['version']==version and grants!=validate_grants(previous['grants']):
                cur.execute('''INSERT INTO saas_ai_tool_grants (tenant_id,agent_id,version,grants,updated_by)
                  VALUES (%s,%s,1,%s::jsonb,%s) ON CONFLICT (tenant_id,agent_id)
                  DO UPDATE SET grants=EXCLUDED.grants,updated_by=EXCLUDED.updated_by,
                                version=saas_ai_tool_grants.version+1''', (tenant,agent,_json(grants),actor))
                _audit(cur,tenant,actor,'ai_tool_grants_changed','ai_agent',agent,{'grants':grants})
                previous = _read_grants(cur,tenant,agent)
        return {'available':True,
                'catalog':[{**tool,'available':True,'modes':list(_MODES[tool['id']])}
                           for tool in catalog() if tool['id'] in _MODES],
                'grants':validate_grants(previous['grants']),'version':previous['version'],
                'operations':_read_operations(cur,tenant,agent,actor)}
