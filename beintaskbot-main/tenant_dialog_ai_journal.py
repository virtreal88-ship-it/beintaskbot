"""Read-only, owner-only diagnostics for the exact open CRM conversation."""
import json
import re
from uuid import UUID

from aiohttp import web

from tenant_ai_agents_api import _expected, _origin
from tenant_ai_dialog_activity import _stamp, page, widget_revision
from tenant_browser_calls_api import body
from tenant_dialog_read_access import HEADERS
from tenant_instagram_ai_journal import _PUBLIC_REASON
from tenant_linear_policy import TenantLinearError
from worker_crm_capacity import dialog_access_io

STATES={'queued','processing','drafted','sent','skipped','failed','unknown'}
PROVIDERS={'connect','kommo','operator_widget','tiktok'}


def normalize(data):
    if not isinstance(data,dict) or set(data)!={'route','source_revision','expected_tenant_id','expected_user_id'}:
        raise ValueError('invalid_request')
    route=data['route']
    if not isinstance(route,dict) or set(route)!={'provider','channel_id','conversation_id','lead_id'}:
        raise ValueError('invalid_route')
    provider,channel,thread,lead=(route[k] for k in ('provider','channel_id','conversation_id','lead_id'))
    if (provider not in PROVIDERS or not isinstance(channel,str) or not isinstance(thread,str)
            or not 1<=len(thread)<=200 or not all(ord(c)>=33 for c in thread)
            or type(lead) is not int or not 0<=lead<2**63 or (lead==0)!=(provider=='tiktok')):
        raise ValueError('invalid_route')
    if provider in {'connect','tiktok'}:channel=str(UUID(channel))
    elif not re.fullmatch(r'[a-zA-Z0-9._:-]{0,160}',channel):raise ValueError('invalid_route')
    revision=data['source_revision']
    if not isinstance(revision,str) or revision and not re.fullmatch(r'[a-f0-9]{64}',revision):
        raise ValueError('invalid_route')
    return {**route,'channel_id':channel},revision


def _owner(member):
    if not member or member.get('active') is not True or member.get('role')!='owner':
        raise TenantLinearError('dialog_unavailable',404)


def _attempts(cur, tenant, route, binding=None, since=None):
    cur.execute("SELECT to_regclass('saas_ai_agent_jobs') IS NOT NULL AS ready")
    if not cur.fetchone()['ready']:
        return []
    args=(tenant,route['provider'],route['channel_id'],route['conversation_id'],route['lead_id'],since,since)
    guard=''
    if binding:
        guard="""AND e.payload->>'journal_account'=%s AND e.payload->>'journal_generation'=%s
                 AND e.payload->>'channel' = j.channel_id
                 AND e.payload->>'lead_id'=j.lead_id::text
                 AND e.payload->>'chat_id'=j.conversation_id"""
        args+=binding.account_id,binding.connection_generation
    cur.execute("""SELECT j.state,j.error_code,j.updated_at AS at
        FROM saas_ai_agent_jobs j JOIN saas_tenant_webhook_events e
          ON e.tenant_id=j.tenant_id AND e.fingerprint=j.event_fingerprint AND e.provider=j.provider
        WHERE j.tenant_id=%s AND j.provider=%s AND j.channel_id=%s
          AND j.conversation_id=%s AND j.lead_id=%s
          AND (%s::timestamptz IS NULL OR e.received_at>=%s::timestamptz) """+guard+
        " ORDER BY j.updated_at DESC LIMIT 10",args)
    return [{'kind':'attempt','status':r['state'],'at':_stamp(r['at']),'time_kind':'status',
             **({'reason':_PUBLIC_REASON.get(r['error_code'],'other')} if r['error_code'] else {})}
            for r in cur.fetchall() if r['state'] in STATES]


def read(profile,route,revision,remote=None):
    from tenant_operator_access import access, assert_route
    from tenant_platform_core import _connect
    provider,channel,thread,lead=(route[k] for k in ('provider','channel_id','conversation_id','lead_id'))
    with _connect() as conn,conn.cursor() as cur:
        # A single consistent view covers membership, binding and the ledger.
        cur.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ')
        tenant,_,policy=access(cur,profile,snapshot_view=True)
        _owner(policy.profile)
        attempts=[]
        coverage='actions'
        since=None
        if provider=='connect':
            selected=assert_route(cur,tenant,policy,provider,thread,channel,lead,
                                  allow_closed_archive=True,owner_overview=True)
            if (str(selected['connect_channel_id']),selected['conversation_id'],selected['lead_id'])!=(channel,thread,lead):
                raise TenantLinearError('dialog_scope_changed',409)
            cur.execute("SELECT created_at FROM saas_connect_channels WHERE tenant_id=%s AND connect_channel_id=%s AND active",
                        (tenant,channel))
            source=cur.fetchone()
            if not source:
                raise TenantLinearError('dialog_scope_changed',409)
            since=max(source['created_at'],selected['created_at'])
            attempts=_attempts(cur,tenant,route,since=since)
            coverage='recorded'
        elif provider=='operator_widget':
            from tenant_operator_widget_queue import authorized
            from tenant_beinsystems_operator_access import widget_allowed
            row,_,widget_policy=authorized(cur,profile,route)
            if not widget_allowed(widget_policy.profile) or not revision or row['revision']!=revision:
                raise TenantLinearError('dialog_scope_changed',409)
            cur.execute("SELECT generation FROM saas_widget_sources WHERE tenant_id=%s AND instance=%s",
                        (tenant,channel))
            generation=(cur.fetchone() or {}).get('generation')
            if not generation:raise TenantLinearError('dialog_scope_changed',409)
            revision=widget_revision(generation,lead,thread)
        elif provider=='tiktok':
            from tenant_external_dialog_route import require_source
            require_source(policy.profile,route)
            if not isinstance(remote,dict) or any(remote.get(k)!=v for k,v in route.items()):
                raise TenantLinearError('dialog_scope_changed',409)
            if not revision or remote['source_revision']!=revision:
                raise TenantLinearError('dialog_scope_changed',409)
        elif provider=='kommo':
            from tenant_crm_relation_identity import current_binding
            from tenant_kommo_board_provenance import revisions
            row=assert_route(cur,tenant,policy,provider,thread,channel,lead)
            binding=current_binding(cur,tenant,lock=False)
            if not binding or not revisions(cur,tenant,'leads',[lead],binding=binding,
                                             expected_raw={str(lead):row['raw']}):
                raise TenantLinearError('dialog_scope_changed',409)
            # Only jobs whose intake explicitly persisted the account generation
            # and exact chat/lead/channel. Never treat bare legacy IDs as proof.
            attempts=_attempts(cur,tenant,route,binding)
            if not attempts:
                raise TenantLinearError('journal_route_unrecorded',409)
            return {'coverage':'recorded','entries':attempts}
        projection=page(cur,tenant,provider,channel,thread,revision=revision if provider!='connect' else None,since=since)
        if 'ai_activity_events' not in projection:
            raise TenantLinearError('journal_unavailable',503)
        events=[{'kind':e['kind'],'at':e['at']} for e in projection['ai_activity_events']]
        return {'coverage':coverage,'entries':sorted(attempts+events,key=lambda e:e['at'],reverse=True)[:20]}


def handler(member, origin, logger):
    def answer(payload,status=200):
        return web.json_response(payload,status=status,headers=HEADERS)

    async def handle(request):
        try:
            _origin(request,origin)
            if request.content_type!='application/json':
                return answer({'error':'invalid_request'},400)
            data=json.loads(await body(request,4096))
            route,revision=normalize(data)
            profile=await dialog_access_io.run(member,request)
            _owner(profile)
            _expected(data,profile)
            remote=None
            if route['provider']=='tiktok':
                from tenant_external_dialog_route import verify
                remote=await verify(profile,route,timeout=2)
                profile=await dialog_access_io.run(member,request)
                _owner(profile)
                _expected(data,profile)
            return answer(await dialog_access_io.run(read,profile,route,revision,remote))
        except TenantLinearError as exc:
            return answer({'error':str(exc) if str(exc)=='journal_route_unrecorded' else 'journal_unavailable'},exc.status)
        except (ValueError,KeyError,TypeError):
            return answer({'error':'invalid_request'},400)
        except web.HTTPException:
            raise
        except Exception:
            if logger:logger.warning('Dialog AI journal temporarily unavailable',exc_info=True)
            return answer({'error':'journal_unavailable'},503)
    return handle
