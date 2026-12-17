"""Existing PWA queue controls over the exact authorized native source scope."""
from dataclasses import asdict,dataclass
import re
import unicodedata

from aiohttp import web

from tenant_dialog_view_preferences import STATES,LIFECYCLES
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_login import Denied,HEADERS,PREFIX,bearer,lock_session
from tenant_mobile_a01_sources import _context,_open,_profile,_seal,_tiktok_binding
from tenant_new_company_priority import settings
from worker_crm_capacity import dialog_io

PANEL=('whatsapp','site','tiktok','instagram')
AGES=('all','new','old')
SEARCH=('whatsapp','site','instagram')
STOCK_AGENT=('whatsapp','site')
LIFE=tuple(x for x in ('all','new','active','completed') if x in LIFECYCLES)
SOURCE_FIELDS={
    'whatsapp':{'search','lifecycle','company_age','agent','state','operator','channel'},
    'site':{'search','lifecycle','company_age','agent','state','operator'},
    'tiktok':{'lifecycle','company_age'},
    'instagram':{'search','lifecycle','company_age','operator'},
}
_AGENT=re.compile(r'(?:unassigned|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\Z')
_CHANNEL=re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z')
_OPERATOR=re.compile(r'(?:mine|[1-9][0-9]{0,17})\Z')


@dataclass(frozen=True)
class Queue:
    search:str=''
    lifecycle:str='all'
    company_age:str='all'
    agent:str=''
    state:str=''
    operator:str=''
    channel:str=''


def parse(source,values):
    if source not in SOURCE_FIELDS or len(values)!=len(set(values)) or set(values)-SOURCE_FIELDS[source]:
        raise Denied(400)
    raw=values.get('search','')
    if not isinstance(raw,str) or len(raw)>150 or any(ord(c)<32 or ord(c)==127 for c in raw):
        raise Denied(400)
    search=unicodedata.normalize('NFC',raw).strip().casefold()
    lifecycle=values.get('lifecycle','all')
    age=values.get('company_age','all')
    agent=values.get('agent','')
    state=values.get('state','')
    operator=values.get('operator','')
    channel=values.get('channel','')
    if (any(not isinstance(x,str) for x in (lifecycle,age,state,agent,operator,channel))
            or lifecycle not in LIFE or age not in AGES or state not in STATES
            or agent and not _AGENT.fullmatch(agent)
            or operator and not _OPERATOR.fullmatch(operator)
            or channel and not _CHANNEL.fullmatch(channel)
            or source in {'site','instagram'} and operator not in ('','mine')):
        raise Denied(400)
    return Queue(search,lifecycle,age,agent,state,operator,channel)


def open_page(scope,token,source,binding,filters,before):
    proof=_open(scope,token,source,'filtered-page',before)
    if not isinstance(proof,list) or len(proof)!=3 or proof[:2]!=[binding,asdict(filters)]:
        raise Denied(409)
    return proof[2]


def next_page(scope,token,source,binding,filters,boundary):
    return (_seal(scope,token,source,'filtered-page',[binding,asdict(filters),boundary])
            if boundary is not None else None)


def native_profile(cur,scope,token):
    from tenant_member_access import hidden_module_pages
    from tenant_operator_access import access
    session=lock_session(cur,scope,token)
    tenant,actor,policy=access(cur,session,'dialogs','view')
    if 'dialogs' in hidden_module_pages(policy):
        raise Denied(404)
    return session,tenant,actor,policy


def _guard(cur,tenant,actor,policy,q,source):
    from tenant_operator_dialogs import _scoped_ai_documents
    from tenant_dialog_access import require_source
    if q.company_age!='all' and not settings(policy.profile)['enabled']:
        raise Denied(409)
    if (q.agent or q.state) and _scoped_ai_documents(policy):
        raise Denied(403)
    if q.agent and q.agent!='unassigned':
        cur.execute("""SELECT 1 FROM saas_ai_agents WHERE tenant_id=%s AND id=%s AND archived_at IS NULL""",
                    (tenant,q.agent))
        if cur.fetchone() is None:
            raise Denied(404)
    if q.operator and source in {'whatsapp','site'}:
        if policy.profile.get('role')!='owner':
            raise Denied(403)
        if q.operator!='mine':
            cur.execute('SELECT 1 FROM saas_tenant_members WHERE tenant_id=%s AND telegram_id=%s AND active',
                        (tenant,int(q.operator)))
            if cur.fetchone() is None:
                raise Denied(404)
    if q.channel:
        require_source(cur,tenant,policy,'connect',q.channel,'view')
        cur.execute('''SELECT 1 FROM saas_connect_channels
                       WHERE tenant_id=%s AND connect_channel_id=%s AND active''',(tenant,q.channel))
        if cur.fetchone() is None:
            raise Denied(404)


def local_authority(connect,scope,token,q,source):
    with connect() as conn,conn.cursor() as cur:
        session,tenant,actor,policy=native_profile(cur,scope,token)
        _guard(cur,tenant,actor,policy,q,source)
    return session


def listing_args(source,q,binding):
    values={'search':q.search,'company_age':q.company_age,'lifecycle':q.lifecycle,
            'agent':q.agent,'state':q.state,'own_work':q.operator=='mine'}
    if q.operator and q.operator!='mine':
        values['work_operator_id']=int(q.operator)
    if source=='whatsapp':
        values.update(sources=('connect',),native_direct_only=True,
                      channel='connect:'+q.channel if q.channel else '')
    else:
        values.update(sources=('operator_widget',),channel='operator_widget:'+binding)
    return values


def local_site(connect,scope,token,session,binding,q,offset):
    from tenant_operator_dialogs import listing
    if local_authority(connect,scope,token,q,'site')!=session:
        raise Denied(404)
    view=listing(session,offset=offset,page_size=20,**listing_args('site',q,binding))
    # Both provider and exact current instance are required even after projection.
    rows=[row for row in view['dialogs'] if row.get('provider')=='operator_widget'
          and str(row.get('channel_id'))==binding]
    if local_authority(connect,scope,token,q,'site')!=session:
        raise Denied(404)
    return {'dialogs':rows,'next_offset':view['next_offset'],
            'agents':view.get('agents',[])}


def local_tiktok(connect,scope,token,session,binding,q,before):
    from tenant_zernio_dialog_read import list_dialogs,staff_list_dialogs
    from tenant_zernio_direct_info import enrich_authorized_result,info_enabled
    from tenant_zernio_company_priority import enrich_authorized_result as age_projection
    import os
    with connect() as conn,conn.cursor() as cur:
        current,tenant,actor,policy=native_profile(cur,scope,token)
        _guard(cur,tenant,actor,policy,q,'tiktok')
        cfg,owner=_tiktok_binding(cur,current)
        if current!=session or [cfg.source_id,cfg.incarnation]!=binding:
            raise Denied(404)
        args={'before':before,'limit':20,'company_age':q.company_age,
              'queue':q.lifecycle if q.lifecycle!='all' else None}
        page=(list_dialogs(cur,current,cfg.source_id,cfg.account_id,cfg.incarnation,fresh_scope=cfg,**args)
              if owner else staff_list_dialogs(cur,current,cfg,**args))
        if info_enabled(os.environ):
            page=enrich_authorized_result(cur,cfg,page,detail=False,include_preview=owner)
        if settings(policy.profile)['enabled']:
            age_projection(cur,current,cfg,page,detail=False)
        return page


async def instagram_page(connect,scope,token,session,binding,q,boundary):
    from tenant_mobile_a01_sources import _instagram_request
    # Like PWA, consume only authorized rows from this gateway window. Use the
    # last *consumed raw* row as the continuation, even if no match was visible.
    offset,prior=boundary if boundary is not None else (0,None)
    raw=await _instagram_request(session,{'limit':'60','offset':str(offset)})
    generation=raw.get('generation')
    if not isinstance(generation,str) or not re.fullmatch(r'[0-9a-f]{32}',generation):
        raise Denied(503)
    if prior is not None and prior!=generation:
        raise Denied(409)
    rows,next_offset=await dialog_io.run(_instagram_window,connect,scope,token,session,binding,q,raw,offset)
    return {'dialogs':rows,'next_offset':[next_offset,generation] if next_offset is not None else None}


def _instagram_window(connect,scope,token,session,binding,q,page,offset):
    from tenant_mobile_a01_sources import _instagram_binding
    from tenant_instagram_work import require_route,route_key,_should_reopen
    from tenant_instagram_company_priority import status_rows
    if page.get('provider')!='instagram' or not isinstance(page.get('dialogs'),list) or len(page['dialogs'])>60:
        raise Denied(503)
    with connect() as conn,conn.cursor() as cur:
        from tenant_policy import TenantPolicy
        who=lock_session(cur,scope,token)
        src,current=_instagram_binding(cur,who)
        tenant,actor=current['tenant_id'],current['telegram_id']
        _guard(cur,tenant,actor,TenantPolicy(current),q,'instagram')
        if who!=session or src!=binding:
            raise Denied(404)
        visible={}
        for row in sorted(page['dialogs'],key=lambda d:d['id']):
            if not row.get('peer'):
                continue
            route=route_key(current,row['id'],row['peer'],row.get('generation',page.get('generation')))
            try:
                work=require_route(cur,current,row['id'],row['peer'],row.get('generation',page.get('generation')))
            except TenantLinearError as e:
                if e.status!=404:
                    raise
                continue
            if _should_reopen(work,row):
                work={}  # Only predict PWA reopen: no GET workflow writes.
            state,operator=work.get('state','waiting'),work.get('operator_id')
            if (q.operator=='mine' and str(operator)!=str(actor)
                    or q.lifecycle=='completed' and state!='closed'
                    or q.lifecycle=='new' and (state!='waiting' or operator or not row.get('last_incoming'))
                    or q.lifecycle=='active' and (state=='closed' or current.get('role')!='owner'
                                                  and state=='accepted' and str(operator)!=str(actor))
                    or q.search and not any(q.search in str(row.get(field) or '').casefold() for field in ('title','username'))):
                continue
            visible[row['id']]={**row,'native_revision':route[-1],
                               'unread':0 if state=='closed' else row.get('unread')}
        ages=(status_rows(cur,current,src,[(r['id'],r['native_revision']) for r in visible.values()])
              if visible and settings(current)['enabled'] else {})
        result=[]
        for idx,row in enumerate(page['dialogs']):
            selected=visible.get(row['id'])
            if not selected:
                continue
            age=ages.get((row['id'],selected['native_revision']),{}).get('company_age')
            if q.company_age!='all' and age!=q.company_age:
                continue
            if age=='new':
                selected['new_companies']=[{'id':'new-company-status'}]
            result.append(selected)
            if len(result)==20:
                return result,(offset+idx+1 if idx+1<len(page['dialogs']) or len(page['dialogs'])==60 else None)
    return result,offset+len(page['dialogs']) if len(page['dialogs'])==60 else None


def options(connect,scope,token):
    from tenant_operator_dialogs import _scoped_ai_documents
    from tenant_dialog_access import require_source
    from tenant_member_access import hidden_module_pages
    from tenant_policy import TenantPolicy
    with connect() as conn,conn.cursor() as cur:
        member=lock_session(cur,scope,token)
        tenant,actor=member['tenant_id'],member['telegram_id']
        policy=TenantPolicy(_profile(cur,member))
        if 'dialogs' in hidden_module_pages(policy):
            raise Denied(404)
        try:
            native_profile(cur,scope,token)
            whatsapp=True
        except (Denied,TenantLinearError) as e:
            if e.status not in (403,404,409):
                raise
            whatsapp=False
        owner=policy.profile.get('role')=='owner'
        age=settings(policy.profile)['enabled']
        ai=not _scoped_ai_documents(policy)
        rows=[]
        if whatsapp:
            cur.execute("""SELECT connect_channel_id::text AS id,name FROM saas_connect_channels
                          WHERE tenant_id=%s AND active ORDER BY name,connect_channel_id""",(tenant,))
            rows=cur.fetchall()
        channels=[]
        for row in rows:
            try:
                require_source(cur,tenant,policy,'connect',row['id'],'view')
            except TenantLinearError as e:
                if e.status not in (403,404):
                    raise
                continue
            channels.append({'id':row['id'],'name':str(row['name'] or 'WhatsApp')[:120]})
        operators=[]
        if owner and channels:
            cur.execute("""SELECT telegram_id::text AS id,display_name FROM saas_tenant_members
                           WHERE tenant_id=%s AND active AND telegram_id<>%s ORDER BY display_name,telegram_id""",(tenant,actor))
            operators=[{'id':row['id'],'name':str(row['display_name'] or 'Employee')[:120]} for row in cur.fetchall()]
    result={}
    if channels:
        result['whatsapp']={'search':'server','lifecycle':list(LIFE),'company_age':list(AGES) if age else ['all'],
            'ai_filters':ai,'operator_filter':'owner' if owner else None,'operators':operators,'channels':channels}
    for source in PANEL[1:]:
        try:
            _context(connect,scope,token,source)
        except (Denied,TenantLinearError) as e:
            if e.status not in (403,404,409):
                raise
            continue
        result[source]={'search':'server' if source in SEARCH else 'loaded',
            'lifecycle':list(LIFE),'company_age':list(AGES) if age else ['all'],
            'ai_filters':ai if source in STOCK_AGENT else False,
            'operator_filter':'mine' if source=='instagram' or (source=='site' and owner) else None}
    return {'sources':result}


def register_options(app,*,gate,connect):
    @gate
    async def get(request,scope):
        if request.query:
            raise Denied(400)
        return web.json_response(await dialog_io.run(options,connect,scope,bearer(request)),headers=HEADERS)
    app.router.add_get(PREFIX+'/dialogs/filter-options',get,allow_head=False)
