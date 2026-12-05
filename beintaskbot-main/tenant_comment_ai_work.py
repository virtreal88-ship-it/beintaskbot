"""Durable action ownership for an exact public comment, not a Direct dialogue."""
from uuid import UUID,uuid4
from tenant_comment_ai_policy import Comment,decision
from tenant_linear_policy import TenantLinearError


def migrate(cur):
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_ai_comment_work(
      tenant_id UUID NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
      provider TEXT NOT NULL CHECK(provider IN ('instagram','tiktok')),
      source_id UUID NOT NULL,generation TEXT NOT NULL,publication TEXT NOT NULL,comment TEXT NOT NULL,
      proof_revision TEXT NOT NULL,agent_id UUID NOT NULL,agent_version INT NOT NULL,
      accepted_by BIGINT,state TEXT NOT NULL DEFAULT 'open'
        CHECK(state IN ('open','generating','draft','publishing','accepted','unknown','cancelled')),
      request_id UUID,execution_actor BIGINT,execution_mode TEXT CHECK(execution_mode IN ('manual','review','automatic')),revision INT NOT NULL DEFAULT 1,
      updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
      PRIMARY KEY(tenant_id,provider,source_id,generation,publication,comment),
      FOREIGN KEY(tenant_id,agent_id) REFERENCES saas_ai_agents(tenant_id,id) ON DELETE CASCADE
    )""")
    cur.execute("""ALTER TABLE saas_ai_comment_work
      ADD COLUMN IF NOT EXISTS reply_digest TEXT,
      ADD COLUMN IF NOT EXISTS dispatch_deadline TIMESTAMPTZ,
      ADD COLUMN IF NOT EXISTS dispatched_at TIMESTAMPTZ""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_ai_comment_work_agent_idx
      ON saas_ai_comment_work(tenant_id,agent_id,state)""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_ai_comment_work_request_idx
      ON saas_ai_comment_work(tenant_id,request_id) WHERE request_id IS NOT NULL""")


_KEY="""tenant_id=%s::uuid AND provider=%s AND source_id=%s::uuid AND generation=%s
         AND publication=%s AND comment=%s"""
_COLUMNS="""accepted_by,state,request_id::text,revision,agent_id::text,agent_version,proof_revision,execution_actor,execution_mode"""


def _scope(tenant,source,comment):
    if type(comment) is not Comment:
        raise TenantLinearError('comment_route_changed',409)
    return (str(UUID(str(tenant))),comment.provider,str(UUID(str(source))),comment.generation,comment.publication,comment.comment)


def lock(cur, tenant, source, comment, agent, version):
    """Reserve exact route and current binding under a row lock before work."""
    key=_scope(tenant,source,comment)
    agent=str(UUID(str(agent)))
    cur.execute("""INSERT INTO saas_ai_comment_work
      (tenant_id,provider,source_id,generation,publication,comment,proof_revision,agent_id,agent_version)
      VALUES(%s::uuid,%s,%s::uuid,%s,%s,%s,%s,%s::uuid,%s) ON CONFLICT DO NOTHING""",
      (*key,comment.revision,agent,version))
    cur.execute(f"SELECT {_COLUMNS} FROM saas_ai_comment_work WHERE {_KEY} FOR UPDATE",key)
    row=cur.fetchone()
    if (not row or row['agent_id']!=agent or row['agent_version']!=version
            or row['proof_revision']!=comment.revision):
        raise TenantLinearError('comment_route_changed',409)
    return key,row


def _update(cur,key,changes,args):
    cur.execute(f"UPDATE saas_ai_comment_work SET {changes},revision=revision+1,updated_at=now() WHERE {_KEY} RETURNING {_COLUMNS}",
        (*args,*key))
    return cur.fetchone()


def accept(cur,tenant,source,comment,agent,version,actor,*,authorized):
    """A current employee claim blocks an automatic reply still generating."""
    if authorized is not True or comment.pending_or_done or type(actor) is not int or actor<=0:
        raise TenantLinearError('comment_unavailable',403)
    key,row=lock(cur,tenant,source,comment,agent,version)
    if row['accepted_by']==actor:
        return row
    if row['accepted_by'] or row['state'] not in ('open','generating','draft','publishing'):
        raise TenantLinearError('comment_already_handled',409)
    if row['state']=='publishing':
        cur.execute(f"SELECT dispatched_at FROM saas_ai_comment_work WHERE {_KEY}",key)
        if cur.fetchone()['dispatched_at'] is not None:
            raise TenantLinearError('comment_already_handled',409)
    return _update(cur,key,"accepted_by=%s,state='open',request_id=NULL,execution_actor=NULL,execution_mode=NULL,reply_digest=NULL,dispatch_deadline=NULL,dispatched_at=NULL",(actor,))


def lease(cur,tenant,source,comment,agent,version,*,actor,selected,authorized,mode,trigger,now,activated_at,scheduled=True):
    """Exactly one chargeable draft request per current comment claim."""
    if selected is not True or authorized is not True:
        raise TenantLinearError('comment_unavailable',403)
    key,row=lock(cur,tenant,source,comment,agent,version)
    action=decision(comment,selected=selected,mode=mode,trigger=trigger,authorized=authorized,
                    staff_id=actor,accepted_by=row['accepted_by'],now=now,activated_at=activated_at,scheduled=scheduled)
    if action not in ('draft','generate') or row['state']!='open':
        return None
    result=_update(cur,key,"state='generating',request_id=%s::uuid,execution_actor=%s,execution_mode=%s",(str(uuid4()),actor,mode))
    return result


def finish_draft(cur,tenant,source,comment,agent,version,request,actor,*,authorized,selected,mode,trigger,now,
                 activated_at,scheduled=True):
    """After generation re-read current source, assigned agent and actor; never sends."""
    if authorized is not True or selected is not True:
        return None
    key,row=lock(cur,tenant,source,comment,agent,version)
    if (row['state']!='generating' or row['request_id']!=str(request)
            or row['execution_actor']!=actor or row['execution_mode']!=mode):
        return None
    action=decision(comment,selected=selected,mode=mode,trigger=trigger,authorized=authorized,
                    staff_id=actor,accepted_by=row['accepted_by'],now=now,activated_at=activated_at,scheduled=scheduled)
    if action not in ('draft','generate'):
        return _update(cur,key,"state='cancelled'",())
    return _update(cur,key,"state='draft'",())


def reserve_automatic_publication(cur,tenant,source,comment,agent,version,request,actor,*,authorized,
                                 selected,mode,now,activated_at,reply_text,scheduled=True):
    """One durable publication attempt. A lost provider acknowledgement is not retried."""
    if authorized is not True or selected is not True:
        return None
    key,row=lock(cur,tenant,source,comment,agent,version)
    if (row['state']!='draft' or row['request_id']!=str(request)
            or row['execution_actor']!=actor or row['execution_mode']!=mode):
        return None
    action=decision(comment,selected=selected,mode=mode,trigger='incoming',authorized=authorized,
                    accepted_by=row['accepted_by'],now=now,activated_at=activated_at,generated=True,scheduled=scheduled)
    if action!='send':
        return None
    from hashlib import sha256
    if not isinstance(reply_text,str) or not reply_text.strip() or len(reply_text.encode())>1000:
        raise TenantLinearError('comment_unavailable',409)
    return _update(cur,key,"state='publishing',reply_digest=%s,dispatch_deadline=clock_timestamp()+interval '90 seconds'",
                   (sha256(reply_text.encode()).hexdigest(),))


def settle_publication(cur,tenant,source,comment,request,*,confirmed):
    """A private gateway receipt settles the single recorded attempt."""
    key=_scope(tenant,source,comment)
    state='accepted' if confirmed is True else 'unknown'
    cur.execute(f"""UPDATE saas_ai_comment_work SET state=%s,revision=revision+1,updated_at=now()
      WHERE {_KEY} AND request_id=%s::uuid AND state='publishing' AND (NOT %s OR dispatched_at IS NOT NULL) RETURNING {_COLUMNS}""",
      (state,*key,str(request),confirmed is True))
    return cur.fetchone()


def cancel_draft(cur,tenant,source,comment,request,actor):
    """Terminate an exact paid draft attempt without changing staff ownership."""
    key=_scope(tenant,source,comment)
    cur.execute(f"""UPDATE saas_ai_comment_work SET state='cancelled',revision=revision+1,updated_at=now()
      WHERE {_KEY} AND request_id=%s::uuid AND execution_actor=%s AND state IN ('generating','draft')""",
      (*key,str(request),int(actor)))
