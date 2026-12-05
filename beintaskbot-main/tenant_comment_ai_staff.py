"""Private staff accept / editable suggestion path, no publication authority."""
import asyncio
import time

from tenant_comment_ai_policy import scope_for,target_fields
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect


def _context(cur,profile,route,*,respect_schedule=True):
    from tenant_ai_agent_schedule import is_open
    from tenant_dialog_access import require_independent_ai
    from tenant_operator_access import access
    from tenant_comment_ai_source import _target

    tenant,actor,policy=access(cur,profile,'dialogs',action='update')
    require_independent_ai(policy)
    if not policy.can_use_chat_ai():
        raise TenantLinearError('ai_permission_required',403)
    _target(policy.profile,route['provider'],route['source_id'])
    cur.execute("""SELECT s.enabled,s.emergency_stop,i.secrets,i.metadata,i.updated_at
       FROM saas_ai_agent_settings s LEFT JOIN saas_tenant_integrations i
        ON i.tenant_id=s.tenant_id AND i.provider='chat_ai'
       WHERE s.tenant_id=%s::uuid FOR SHARE OF s""",(tenant,))
    config=cur.fetchone() or {}
    if not config.get('enabled') or config.get('emergency_stop') or (config.get('metadata') or {}).get('copilot_enabled') is False:
        raise TenantLinearError('ai_company_not_ready',409)
    cur.execute("""SELECT id::text,version,mode,model,name,instructions,schedule,language,scopes
      FROM saas_ai_agents WHERE tenant_id=%s::uuid AND enabled AND archived_at IS NULL
      AND role='primary' ORDER BY id FOR SHARE""",(tenant,))
    eligible=[]
    for row in cur.fetchall():
        scoped=scope_for(row['scopes'],route['provider'],route['source_id'])
        if (scoped and scoped.get('comment_generation')==route['generation']
                and type(scoped.get('comment_activated_at')) is int
                and (not respect_schedule or is_open(row['schedule'] or {}))
                and row['model']):
            eligible.append({**row,'activated_at':scoped['comment_activated_at'],
                'instructions':'\n'.join(filter(None,(row['instructions'],scoped.get('instructions'))))})
    if len(eligible)!=1:
        raise TenantLinearError('comment_agent_unavailable',409)
    return tenant,actor,{**config,'manual_text_only':True},eligible[0]


def _check(profile,route,kind):
    with _connect() as conn,conn.cursor() as cur:
        return _context(cur,profile,route,respect_schedule=kind!='accept')


def _claim(profile,route,current,kind):
    from tenant_ai_agent_schedule import is_open
    from tenant_comment_ai_work import accept,lease,migrate

    with _connect() as conn:
        # Additive schema, outside the route/user/agent locks.
        with conn.cursor() as cur:
            migrate(cur)
        conn.commit()
        with conn.cursor() as cur:
            tenant,actor,_,agent=_context(cur,profile,route,respect_schedule=kind!='accept')
            arguments=(tenant,route['source_id'],current,agent['id'],agent['version'])
            if kind=='accept':
                accepted=accept(cur,*arguments,actor,authorized=True)
                if agent['mode']!='review':
                    return actor,agent,accepted,None
            else:
                if agent['mode']!='manual':
                    raise TenantLinearError('comment_ai_mode_changed',409)
                accepted=None
            job=lease(cur,*arguments,actor=actor,selected=True,authorized=True,mode=agent['mode'],
                      trigger='accepted' if kind=='accept' else 'button',now=int(time.time()),
                      activated_at=agent['activated_at'],scheduled=is_open(agent['schedule'] or {}))
            return actor,agent,accepted,job


def _finish(profile,route,current,actor,agent,job,kind):
    from tenant_comment_ai_work import finish_draft

    with _connect() as conn,conn.cursor() as cur:
        tenant,fresh_actor,_,fresh=_context(cur,profile,route)
        if actor!=fresh_actor or any(fresh[k]!=agent[k] for k in ('id','version','mode','activated_at')):
            raise TenantLinearError('comment_ai_mode_changed',409)
        return finish_draft(cur,tenant,route['source_id'],current,agent['id'],agent['version'],job,
                            actor,authorized=True,selected=True,mode=agent['mode'],now=int(time.time()),
                            trigger='accepted' if kind=='accept' else 'button',activated_at=agent['activated_at'])


def _cancel(profile,route,current,request):
    """Metered generation may have happened already; never silently rerun."""
    from tenant_comment_ai_work import cancel_draft
    with _connect() as conn,conn.cursor() as cur:
        cancel_draft(cur,profile['tenant_id'],route['source_id'],current,request,profile['telegram_id'])


async def staff(profile,route,kind):
    from tenant_comment_ai_source import generate_draft,read
    if kind not in ('accept','draft'):
        raise TenantLinearError('invalid_request',400)
    required={'provider','source_id','generation','publication','comment'}
    if not isinstance(route,dict) or set(route)!=required:
        raise TenantLinearError('invalid_request',400)
    provider,generation,publication,comment=(route[k] for k in ('provider','generation','publication','comment'))
    target_fields(provider,generation,publication,comment)
    source=route['source_id']
    await asyncio.to_thread(_check,profile,route,kind)
    args=(profile,provider,source,generation,publication,comment)
    current=await read(*args)
    actor,agent,accepted,job=await asyncio.to_thread(_claim,profile,route,current,kind)
    if not job:
        return {'state':'accepted' if accepted else 'unavailable'}

    def context(cur):
        tenant,fresh_actor,config,fresh=_context(cur,profile,route)
        if actor!=fresh_actor or any(fresh[k]!=agent[k] for k in ('id','version','mode','activated_at')):
            raise TenantLinearError('comment_ai_mode_changed',409)
        return tenant,actor,config,fresh

    loop=asyncio.get_running_loop()
    def recheck():
        latest=asyncio.run_coroutine_threadsafe(read(*args),loop).result(timeout=8)
        if latest.revision!=current.revision or latest.pending_or_done:
            raise TenantLinearError('comment_route_changed',409)
        if not _finish(profile,route,latest,actor,agent,job['request_id'],kind):
            raise TenantLinearError('comment_route_changed',409)

    try:
        result=await asyncio.to_thread(generate_draft,profile,source,current,job['request_id'],context,recheck)
    except Exception:
        await asyncio.to_thread(_cancel,profile,route,current,job['request_id'])
        raise
    return {'state':'draft','text':result['text']}
