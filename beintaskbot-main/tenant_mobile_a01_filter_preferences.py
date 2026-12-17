"""Native view-only personal settings, saved sparsely with an optimistic revision."""
import json
import re

from aiohttp import web

from tenant_browser_calls_api import body
from tenant_dialog_view_preferences import _save_member_preference, validate as pwa_validate
from tenant_linear_policy import TenantLinearError
from tenant_mobile_a01_filters import (PANEL,SOURCE_FIELDS,_guard,native_profile,parse)
from tenant_mobile_a01_login import Denied,HEADERS,ORIGIN,PREFIX,bearer,lock_session
from tenant_mobile_a01_source_actions import _unique
from tenant_mobile_a01_sources import _instagram_binding,_site_binding,_tiktok_binding
from worker_crm_capacity import dialog_io

KEY='dialog_native_view'
MAX_REV=2**63-1
VERSION=re.compile(r'(?:0|[1-9][0-9]{0,18})\Z')
PROVIDERS={'connect':'whatsapp','operator_widget':'site','tiktok':'tiktok','instagram':'instagram'}


def _revision(value):
    if not isinstance(value,str) or not VERSION.fullmatch(value) or not 0<=int(value)<MAX_REV:
        raise Denied(400)
    return int(value)


def _patch(data):
    if type(data)is not dict:
        raise Denied(400)
    rev=_revision(data.get('revision'))
    if set(data)=={'revision','active_panel'}:
        panel=data['active_panel']
        if panel is not None and (not isinstance(panel,str) or panel not in PANEL):
            raise Denied(400)
        return rev,True,panel,None
    if set(data)=={'revision','panel','filters'}:
        panel=data['panel']
        filters=data['filters']
        if not isinstance(panel,str) or panel not in PANEL or type(filters)is not dict or 'search' in filters:
            raise Denied(400)
        parse(panel,filters)
        return rev,False,panel,filters
    raise Denied(400)


def _visible(cur,session,tenant,policy,panel):
    try:
        if panel=='site':
            _site_binding(cur,session)
        elif panel=='instagram':
            _instagram_binding(cur,session)
        elif panel=='tiktok':
            _tiktok_binding(cur,session)
        elif panel=='whatsapp':
            from tenant_dialog_access import require_source
            cur.execute("""SELECT connect_channel_id::text AS id FROM saas_connect_channels
                WHERE tenant_id=%s AND active ORDER BY connect_channel_id""",(tenant,))
            for row in cur.fetchall():
                try:
                    require_source(cur,tenant,policy,'connect',row['id'],'view')
                except TenantLinearError as error:
                    if error.status not in (403,404):
                        raise
                else:
                    return True
            return False
        else:
            return False
    except (Denied,TenantLinearError) as error:
        if error.status not in (403,404,409):
            raise
        return False
    return True


def _initial(policy):
    try:
        value=pwa_validate(policy.member_settings.get('dialog_view'))
    except TenantLinearError:
        return {'revision':0,'active_panel':None,'filters_by_panel':{}}
    source=value.get('sources') or []
    channel=value['channel'].split(':',1)
    panel=PROVIDERS.get(channel[0]) if len(channel)==2 else None
    if not panel and len(source)==1:
        panel=PROVIDERS.get(source[0])
    filters={}
    for key in PANEL:
        f={'lifecycle':value['lifecycle'],'company_age':value.get('company_age','all')}
        if 'agent' in SOURCE_FIELDS[key]:
            f.update(agent=value['agent'],state=value['state'])
        if key=='whatsapp' and len(channel)==2 and channel[0]=='connect' and channel[1]!='*':
            f['channel']=channel[1]
        filters[key]=f
    return {'revision':0,'active_panel':panel,'filters_by_panel':filters}


def _stored(policy):
    row=policy.member_settings.get(KEY)
    if not isinstance(row,dict) or type(row.get('revision')) is not int or not 0<row['revision']<MAX_REV:
        return _initial(policy)
    return {'revision':row['revision'],'active_panel':row.get('active_panel'),
            'filters_by_panel':row['filters_by_panel'] if isinstance(row.get('filters_by_panel'),dict) else {}}


def _project(cur,tenant,actor,policy,row,visible):
    choices={}
    for panel in visible:
        value=row['filters_by_panel'].get(panel)
        if not isinstance(value,dict):
            continue
        filtered={}
        for name in SOURCE_FIELDS[panel]-{'search'}:
            if name not in value:
                continue
            try:
                # A single revoked optional control must not reset other saved filters.
                _guard(cur,tenant,actor,policy,parse(panel,{name:value[name]}),panel)
            except (Denied,TenantLinearError) as error:
                if error.status not in (400,403,404,409):
                    raise
            else:
                filtered[name]=value[name]
        choices[panel]=filtered
    panel=row['active_panel']
    return {'revision':str(row['revision']),'active_panel':panel if panel in visible else None,
            'filters_by_panel':choices}


def execute(connect,scope,token,patch=None):
    with connect() as conn,conn.cursor() as cur:
        if patch is not None:
            # Serialize this presentation subkey only, before policy/share locks.
            initial=lock_session(cur,scope,token)
            cur.execute("SET LOCAL lock_timeout='1500ms'")
            cur.execute("""SELECT pg_advisory_xact_lock(hashtextextended(
                              'native-dialog-preference:' || %s || ':' || %s,0))""",
                        (str(initial['tenant_id']),str(initial['telegram_id'])))
        session,tenant,actor,policy=native_profile(cur,scope,token)
        visible=[panel for panel in PANEL if _visible(cur,session,tenant,policy,panel)]
        row=_stored(policy)
        if patch is not None:
            rev,panel_only,panel,filters=patch
            if rev!=row['revision'] or rev>=MAX_REV-1:
                raise Denied(409)
            if panel is not None and panel not in visible:
                raise Denied(404)
            if panel_only:
                row['active_panel']=panel
            else:
                q=parse(panel,filters)
                _guard(cur,tenant,actor,policy,q,panel)
                row['filters_by_panel']={**row['filters_by_panel'],panel:filters}
            row['revision']=rev+1
            _save_member_preference(cur,tenant,actor,KEY,row)
        return _project(cur,tenant,actor,policy,row,visible)


def register_preferences(app,*,gate,connect):
    @gate
    async def get(request,scope):
        if request.query:
            raise Denied(400)
        result=await dialog_io.run(execute,connect,scope,bearer(request))
        return web.json_response(result,headers=HEADERS)

    @gate
    async def patch(request,scope):
        if (request.query or request.content_type!='application/json' or request.headers.get('Content-Encoding')
                or request.headers.get('Origin') not in (None,ORIGIN)):
            raise Denied(403)
        try:
            args=_patch(json.loads(await body(request,4096),object_pairs_hook=_unique))
        except TenantLinearError:
            raise
        except (TypeError,ValueError,UnicodeError,RecursionError):
            raise Denied(400) from None
        result=await dialog_io.run(execute,connect,scope,bearer(request),args)
        return web.json_response(result,headers=HEADERS)

    path=PREFIX+'/dialogs/preferences'
    app.router.add_get(path,get,allow_head=False)
    app.router.add_patch(path,patch)
