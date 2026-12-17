"""Tenant-isolated operator dialog projection and local display-name overrides."""
import asyncio
import queue
import threading
import json
import re
from functools import partial
from uuid import UUID
from aiohttp import web
from tenant_ai_agents_api import _expected, _origin
from tenant_linear_policy import TenantLinearError
from tenant_operator_dialogs import listing,history,colleague_options,save_display_name,mark_read,mark_all_read
from tenant_ai_group_coordination import configure as configure_group, register_employee, legacy_resolution_preview
from tenant_operator_assignment import options as assignment_options, assign as assign_agent, bulk_preview as assignment_bulk_preview, bulk_apply as assignment_bulk_apply
from tenant_operator_continuation import options as continuation_options, grant as grant_continuation
from tenant_operator_legacy import options as legacy_options, recover as recover_legacy
from tenant_operator_copilot import run_web_dialog as run_copilot
from tenant_connect_avatars import get_avatar
from tenant_group_participants import get_participants
from tenant_read_timing import ReadTiming
from worker_crm_capacity import avatar_auth_io, session_io, dialog_io, dialog_revision_io, CapacityUnavailable
from tenant_operator_access import observed_operator
from tenant_dialog_access import sources as dialog_sources
from tenant_dialog_lifecycle import mutate as dialog_lifecycle
from tenant_dialog_presence import get_status as presence_status, set_status as presence_set_status
from tenant_dialog_view_preferences import company_panel_preferences, preferences as dialog_view_preferences


class GroupWorkUpdates:
    """Wake bounded, scoped revision readers after a committed change."""
    def __init__(self, timeout=10, *, reject_when_full=False):
        self.timeout=timeout
        self.reject_when_full=reject_when_full
        self.waiters={}

    async def read(self, profile, conversation, known_revision, read_revision, *, revision_fields=("revision",)):
        scope=(str(profile['tenant_id']),conversation)
        actor=(scope[0],str(profile['telegram_id']))
        if len(self.waiters)>=128 or sum(owner==actor for _,owner in self.waiters.values())>=3:
            if self.reject_when_full:
                raise CapacityUnavailable()
            return await read_revision()
        changed=asyncio.Event()
        self.waiters[changed]=(scope,actor)
        try:
            # Subscribe before reading so a concurrent acceptance wakes the card.
            result=await read_revision()
            revisions = tuple(result.get(field) for field in revision_fields)
            known = (known_revision,) if len(revision_fields) == 1 else known_revision
            if revisions != known:
                return result
            try:
                await asyncio.wait_for(changed.wait(),timeout=self.timeout)
            except TimeoutError:
                pass
            return await read_revision()
        finally:
            self.waiters.pop(changed,None)

    def publish(self, profile, conversation):
        scope=(str(profile['tenant_id']),conversation)
        for changed,(key,_) in self.waiters.items():
            if key==scope:
                changed.set()


class DialogListObserver:
    """Bounded background writer; CRM responses never wait on alert storage."""
    def __init__(self, capacity=64, record=None):
        self._queue = queue.Queue(maxsize=capacity)
        self._record = record
        self._thread = None
        self._lock = threading.Lock()

    def submit(self, tenant, failed, logger, signal='dialog_list'):
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, daemon=True)
                self._thread.start()
        try:
            self._queue.put_nowait((str(tenant), bool(failed), logger, signal))
        except queue.Full:
            logger.warning('CRM dialog list alert checkpoint queue full')

    def _run(self):
        while True:
            tenant, failed, logger, signal = self._queue.get()
            try:
                if self._record is not None:
                    if signal == 'dialog_list': self._record(tenant, failed)
                    else: self._record(tenant, signal, failed)
                elif signal == 'dialog_list':
                    from tenant_owner_operational_alerts import observe_dialog_list
                    observe_dialog_list(tenant, failed=failed)
                else:
                    from tenant_owner_operational_alerts import observe_dialog_operation
                    observe_dialog_operation(tenant, signal, failed=failed)
            except Exception:
                logger.warning('CRM dialog list alert checkpoint unavailable')
            finally:
                self._queue.task_done()


_dialog_list_observer = DialogListObserver()


def handler(member_from_request,origin,logger,resource, *, group_work_updates=None,message_updates=None,crm_request=None):
    async def handle(request):
        headers={'Cache-Control':'no-store'}
        scope_verified=False
        dialog_list_attempt=False
        dialog_history_attempt=False
        dialog_operation_attempt=None
        revision_read=resource=='history' and request.query.get('group_work_revision')=='1'
        timing=ReadTiming(1 if resource=='dialogs' else 2,logger) if request.method=='GET' and resource in {'dialogs','history'} and not revision_read else None
        try:
            if timing:
                profile = await session_io.run(timing.authenticate, member_from_request, request)
            else:
                pool = avatar_auth_io if resource == 'avatar' else session_io
                profile = await pool.run(member_from_request, request)
            if not profile:raise TenantLinearError('Нет доступа.',403)
            query=request.query
            if request.method=='GET':
                # Optional identity binding for newer clients; authorization remains unchanged.
                if 'X-Tenant-Id' in request.headers or 'X-User-Id' in request.headers:
                    _expected({'expected_tenant_id':request.headers.get('X-Tenant-Id'),'expected_user_id':request.headers.get('X-User-Id')},profile)
                    scope_verified=True
                if resource=='copilot' and query.get('saved_only')=='1':
                    _expected(query,profile)
                    from tenant_saved_only_copilot import preflight
                    result=await asyncio.to_thread(preflight,profile,dict(query))
                elif resource=='message_updates':
                    from tenant_dialog_message_revision import read_revision
                    if not scope_verified:
                        _expected(query,profile)
                    channel,conversation=query.get('channel_id',''),query.get('conversation_id','')
                    selected=None
                    if channel or conversation:
                        if not channel or not 0<len(conversation)<=180:
                            raise ValueError('Invalid selected dialog')
                        selected=(str(UUID(channel)),conversation)
                    initial = True
                    since = None
                    if selected and query.get('selected_changes')=='1' and query.get('revision')!='0':
                        from datetime import datetime
                        since = datetime.fromisoformat(query.get('revision','')[:80])
                    known_company = query.get('company_revision')
                    if known_company is not None and known_company != '0':
                        known_company = str(UUID(known_company))

                    async def read_message_revision():
                        nonlocal initial
                        current=profile if initial else await session_io.run(member_from_request,request)
                        initial=False
                        if not current:
                            raise TenantLinearError('Нет доступа.',403)
                        _expected({'expected_tenant_id':profile['tenant_id'],
                                   'expected_user_id':profile['telegram_id']},current)
                        return await dialog_revision_io.run(read_revision,current,selected,
                            include_company=known_company is not None, **({'since':since} if since is not None else {}))

                    known=query.get('revision','')
                    if message_updates and 0<len(known)<=80:
                        if known_company is None:
                            result=await message_updates.read(profile,'',known,read_message_revision)
                        else:
                            result=await message_updates.read(profile,'',(known,known_company),read_message_revision,
                                revision_fields=('revision','company_revision'))
                    else:
                        result=await read_message_revision()
                elif resource=='presence':
                    _expected(query,profile)
                    result=await asyncio.to_thread(presence_status,profile)
                elif resource=='company_panel_preferences':
                    if not scope_verified:
                        _expected(query,profile)
                    result=await asyncio.to_thread(company_panel_preferences,profile)
                elif resource=='view_preferences':
                    result=await asyncio.to_thread(dialog_view_preferences,profile)
                elif resource=='sources':
                    result=await asyncio.to_thread(dialog_sources,profile)
                elif resource=='group_participants':
                    result=await get_participants(profile,dict(query))
                elif resource=='transfer_candidates':
                    if not scope_verified:
                        _expected(query,profile)
                    from tenant_dialog_lifecycle import transfer_candidates
                    result=await asyncio.to_thread(transfer_candidates,profile,dict(query))
                elif resource=='transfer_details':
                    from tenant_dialog_lifecycle import transfer_details
                    result=await asyncio.to_thread(transfer_details,profile,dict(query))
                elif resource=='deal_dialogs':
                    _expected(query,profile)
                    from tenant_deal_dialogs import read_for_request
                    result=await read_for_request(request,profile,query.get('source'),query.get('deal_id'))
                elif resource=='crm_relations':
                    _expected(query,profile)
                    from tenant_dialog_crm_relations import read
                    result=await asyncio.to_thread(read,profile,dict(query))
                elif resource=='deal_dialog_history':
                    _expected(query,profile)
                    from tenant_deal_dialog_links import history as deal_history
                    result=await asyncio.to_thread(deal_history,profile,query.get('source'),
                        query.get('deal_id'),query.get('link_id'),query.get('before'))
                elif resource=='deal_dialog_phone_candidates':
                    _expected(query,profile)
                    from tenant_deal_dialog_links import phone_candidates
                    result=await asyncio.to_thread(phone_candidates,profile,query.get('deal_id'),query.get('message_id'))
                elif resource=='contact_phone':
                    from tenant_contact_phone import get_phone
                    result=await get_phone(profile,dict(query))
                elif resource=='avatar':
                    content,mime=await get_avatar(profile,dict(query))
                    return web.Response(body=content,content_type=mime,headers={
                        'Cache-Control':'private, max-age=3600',
                        'X-Content-Type-Options':'nosniff','Vary':'Cookie'})
                elif resource=='dialogs' and query.get('colleague_options')=='1':
                    if 'include_unread_count' in query:
                        raise TenantLinearError('Некорректный режим диалогов.',400)
                    _expected(query,profile)
                    if 'observed_operator_id' in query:
                        raise TenantLinearError('Некорректный режим просмотра.',400)
                    result=await timing.run(colleague_options,profile)
                elif resource=='dialogs':
                    colleague=observed_operator(query,incompatible=('search_overview','owner_overview',
                        'completion_preview','paired_history','mixed_history_card','own_work','work_operator_id','unread_only'))
                    if colleague is not None:
                        _expected(query,profile)
                    options={'combine_history':True} if query.get('paired_history')=='1' else {}
                    if options and query.get('mixed_history_card')=='1':
                        options['allow_mixed_history_card']=True
                    if colleague is None and query.get('defer_busy_groups')=='1':
                        options['defer_busy_groups']=True
                    if query.get('completion_preview')=='1': options['completion_preview']=True
                    if 'unread_only' in query:
                        if query['unread_only']!='1' or options.get('completion_preview'):
                            raise TenantLinearError('Некорректный режим диалогов.',400)
                        options['unread_only']=True
                    if 'include_unread_count' in query:
                        if query.getall('include_unread_count')!=['1'] or colleague is not None or options.get('completion_preview'):
                            raise TenantLinearError('Некорректный режим диалогов.',400)
                        if not scope_verified or ('expected_tenant_id' in query or 'expected_user_id' in query):
                            _expected(query,profile)
                        options['include_unread_count']=True
                    if 'lifecycle' in query: options['lifecycle']=query['lifecycle']
                    if 'page_size' in query:
                        page_size=query['page_size']
                        if not re.fullmatch(r'[1-9][0-9]?',page_size) or int(page_size)>50:
                            raise TenantLinearError('Некорректный размер страницы.',400)
                        options['page_size']=int(page_size)
                    if 'sources' in query:
                        options['sources']=query['sources'].split(',') if query['sources'] else ()
                    if 'company_age' in query:
                        options['company_age']=query['company_age']
                    if query.get('search_overview')=='1' and query.get('search','').strip():
                        _expected(query,profile)
                        options['search_overview']=True
                    if query.get('owner_overview')=='1':
                        _expected(query,profile)
                        options['owner_overview']=True
                    if query.get('own_work')=='1':
                        _expected(query,profile)
                        options['own_work']=True
                    if 'work_operator_id' in query:
                        _expected(query,profile)
                        employee=query['work_operator_id']
                        if not re.fullmatch(r'[1-9][0-9]{0,18}',employee) or int(employee)>=2**63:
                            raise TenantLinearError('Некорректный сотрудник.',400)
                        options['work_operator_id']=int(employee)
                    if colleague is not None:
                        options['observed_operator_id']=colleague
                    elif query.get('message_revision')=='1':
                        options['include_message_revision']=True
                    read=partial(listing,**options) if options else listing
                    from tenant_owner_operational_alerts import is_dialog_list_request
                    dialog_list_attempt = is_dialog_list_request(resource, request.method, query)
                    result=await timing.run(read,profile,query.get('search',''),query.get('channel',''),query.get('agent',''),query.get('state',''),query.get('offset',0))
                elif revision_read:
                    _expected(query,profile)
                    if query.get('provider')!='connect':
                        raise TenantLinearError('Диалог не найден.',404)
                    from tenant_dialog_group_work import read_revision
                    conversation=query.get('conversation_id')
                    async def read_group_revision():
                        current=await session_io.run(member_from_request, request)
                        if not current:
                            raise TenantLinearError('Нет доступа.',403)
                        _expected(query,current)
                        return await dialog_io.run(read_revision,current,query.get('channel_id'),
                            conversation,query.get('lead_id'))
                    known=query.get('known_group_work_revision','')
                    if group_work_updates and 0<len(known)<=80:
                        result=await group_work_updates.read(profile,conversation,known,read_group_revision)
                    else:
                        result=await dialog_io.run(read_revision,profile,query.get('channel_id'),
                            conversation,query.get('lead_id'))
                elif resource=='history':
                    colleague=observed_operator(query,incompatible=('search_overview','owner_overview',
                        'support_case_only','paired_history','paired_history_redirect','anchor',
                        'operator_events','shared_reminder_events','internal_comments'))
                    if colleague is not None:
                        _expected(query,profile)
                    case_only=query.get('support_case_only')=='1'
                    options={'combine_history':True} if query.get('paired_history')=='1' else {}
                    if not case_only and query.get('compact_history')=='1':
                        options['message_limit']=10
                        # Older clients may still consume the embedded recipient list.
                        if (query.get('provider')=='connect' and not (query.get('before') or query.get('anchor'))
                                and request.headers.get('X-Dialog-Defer-Transfer-Targets')=='1'):
                            options['include_transfer_targets']=False
                    # The compact right-panel read never enriches messages or
                    # selects staff timeline metadata, even with both flags.
                    if case_only:
                        options={'support_case_only':True}
                    elif any(query.get(flag)=='1' for flag in ('operator_events','shared_reminder_events','internal_comments')):
                        _expected(query,profile)
                        if options.get('combine_history') and query.get('paired_history_redirect')=='1':
                            options['redirect_paired_history']=True
                        if query.get('operator_events')=='1':
                            options.update(include_operator_events=True,operator_events_revision=query.get('operator_events_revision'))
                        if query.get('shared_reminder_events')=='1':
                            options['include_shared_reminder_events']=True
                        if query.get('internal_comments')=='1':
                            options['include_internal_comments']=True
                    if not case_only and query.get('owner_overview')=='1':
                        _expected(query,profile)
                        options['owner_overview']=True
                    if not case_only and query.get('search_overview')=='1' and query.get('search','').strip():
                        _expected(query,profile)
                        options.update(search_overview=True,search=query.get('search',''))
                    if colleague is not None:
                        options['observed_operator_id']=colleague
                    read=partial(history,**options) if options else history
                    dialog_history_attempt=True
                    result=await timing.run(read,profile,query.get('provider',''),query.get('lead_id'),query.get('channel_id',''),query.get('conversation_id',''),
                        None if case_only else query.get('before'),None if case_only else query.get('anchor'))
                    dialog=result.get('dialog') or {}
                    group_refresh=query.get('group_work_refresh')=='1' and dialog.get('group_work_revision')
                    if (not case_only and not group_refresh and not dialog.get('archive_read_only')
                            and query.get('defer_delivery_status')!='1'):
                        from tenant_message_delivery import enrich_history
                        result=await enrich_history(profile,result)
                elif resource=='agent_assignment':
                    result=await asyncio.to_thread(assignment_options,profile,dict(query))
                elif resource=='agent_assignment_bulk':
                    result=await asyncio.to_thread(assignment_bulk_preview,profile,query.get('channel_id'),query.get('agent_id'))
                elif resource=='group_legacy_resolution':
                    _expected(query,profile)
                    result=await asyncio.to_thread(legacy_resolution_preview,profile,dict(query))
                elif resource in {'legacy_recovery','legacy_continuation'}:
                    _expected(query,profile)
                    result=await asyncio.to_thread(continuation_options if resource=='legacy_continuation' else legacy_options,profile,dict(query))
                else:
                    raise TenantLinearError('Метод не поддерживается.',405)
            else:
                _origin(request,origin)
                if request.method!='POST' or resource not in {'presence','view_preferences','company_panel_preferences','dialogs_lifecycle','dialogs_remove','sources','display_name','agent_assignment','agent_assignment_bulk','group_coordination','group_staff','legacy_recovery','legacy_continuation','copilot','dialogs_read','dialogs_read_all','dialogs_delivery_statuses','dialog_duplicates','dialog_duplicate_preview','contact_display_phone','dialog_history_merges','quick_replies','internal_comments','deal_dialog_link','crm_contact'} or request.content_type!='application/json':
                    raise TenantLinearError('Метод не поддерживается.',405)
                if request.content_length is not None and request.content_length>20_000:
                    raise TenantLinearError('Слишком большой запрос.',413)
                raw=await request.read()
                if len(raw)>20_000: raise TenantLinearError('Слишком большой запрос.',413)
                data=json.loads(raw)
                if not isinstance(data,dict): raise TenantLinearError('Некорректный запрос.')
                _expected(data,profile)
                payload={key:value for key,value in data.items() if key not in {'expected_tenant_id','expected_user_id'}}
                if 'observed_operator_id' in payload:
                    raise TenantLinearError('Режим просмотра не допускает изменений.',403)
                if resource=='dialogs_remove':
                    from tenant_operator_dialog_removal import remove
                    result=await asyncio.to_thread(remove,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='deal_dialog_link':
                    from tenant_deal_dialog_links import attach
                    result=await asyncio.to_thread(attach,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='crm_contact':
                    _expected(payload,profile)
                    from tenant_dialog_crm_relations import save_contact
                    result=await asyncio.to_thread(save_contact,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='dialog_history_merges':
                    from tenant_dialog_history_merge_jobs import action as history_merge_action
                    return web.json_response({'success':True,'result':{'job':await asyncio.to_thread(history_merge_action,profile,payload)}},headers=headers)
                if resource=='dialog_duplicates':
                    # Query text may contain an exact phone; do not put it in access-log URLs.
                    from tenant_dialog_duplicates import discover
                    return web.json_response({'success':True,'result':await asyncio.to_thread(discover,profile,payload)},headers=headers)
                if resource in {'dialog_duplicate_preview','contact_display_phone'}:
                    from tenant_dialog_duplicate_actions import preview, save_phone
                    action={'dialog_duplicate_preview':preview,
                            'contact_display_phone':save_phone}[resource]
                    return web.json_response({'success':True,'result':await asyncio.to_thread(action,profile,payload)},headers=headers)
                if resource=='internal_comments':
                    from tenant_dialog_internal_comments import save as save_comment
                    result=await asyncio.to_thread(save_comment,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='dialogs_delivery_statuses':
                    from tenant_operator_dialogs import delivery_status_candidates
                    prepared=await asyncio.to_thread(delivery_status_candidates,profile,payload)
                    from tenant_message_delivery import enrich_history
                    enriched=await enrich_history(profile,prepared)
                    result={'statuses':{str(message['id']):message['delivery_state']
                        for message in enriched['messages'] if message.get('delivery_state')}}
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='copilot' and payload.get('action')=='reply_draft':
                    from tenant_dialog_reply_draft import draft, kommo_draft
                    if payload.get('provider')=='kommo' and crm_request is not None:
                        result=await kommo_draft(profile,payload,crm_request)
                    else:
                        result=await asyncio.to_thread(draft,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='quick_replies':
                    from tenant_dialog_quick_replies import quick_replies
                    result=await asyncio.to_thread(quick_replies,profile,payload)
                    return web.json_response({'success':True,'result':result},headers=headers)
                if resource=='dialogs_lifecycle' and payload.get('action') in {'accept','start','close'}:
                    dialog_operation_attempt='dialog_'+payload['action']
                result=await asyncio.to_thread(presence_set_status if resource=='presence' else dialog_view_preferences if resource=='view_preferences' else company_panel_preferences if resource=='company_panel_preferences' else dialog_lifecycle if resource=='dialogs_lifecycle' else dialog_sources if resource=='sources' else mark_read if resource=='dialogs_read' else mark_all_read if resource=='dialogs_read_all' else run_copilot if resource=='copilot' else assignment_bulk_apply if resource=='agent_assignment_bulk' else grant_continuation if resource=='legacy_continuation' else recover_legacy if resource=='legacy_recovery' else register_employee if resource=='group_staff' else configure_group if resource=='group_coordination' else assign_agent if resource=='agent_assignment' else save_display_name,profile,payload)
                if group_work_updates and resource=='dialogs_lifecycle' and result.get('group_changed'):
                    group_work_updates.publish(profile,payload.get('conversation_id'))
            payload={'success':True,'result':result}
            if (request.method=='GET' and resource in {'dialogs','history'} and scope_verified
                    and request.headers.get('X-Dialog-Cache')=='1'):
                from tenant_dialog_cache import encode_page, permits_read_window
                payload=encode_page(result,'dialogs' if resource=='dialogs' else 'messages',
                                    request.headers.get('X-Dialog-Rows',''),request.headers.get('X-Dialog-Context',''))
                if resource=='dialogs' and 'cache_page' in payload:
                    payload['cache_page']['online_only']=True
                if resource=='history' and 'cache_page' in payload and permits_read_window(query,result):
                    payload['cache_page']['read_window_ms']=15000
            response=web.json_response(payload,headers=headers)
            if timing:
                response.headers['Server-Timing'] = timing.response_header()
            if dialog_list_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], False, logger)
            if dialog_history_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], False, logger, 'dialog_history')
            if dialog_operation_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], False, logger, dialog_operation_attempt)
            return response
        except CapacityUnavailable:
            if dialog_list_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], True, logger)
            if dialog_history_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], True, logger, 'dialog_history')
            if dialog_operation_attempt:
                _dialog_list_observer.submit(profile['tenant_id'], True, logger, dialog_operation_attempt)
            return web.json_response({'success':False,'error':'Диалоги временно недоступны.'}, status=503, headers=headers)
        except TenantLinearError as error:
            if dialog_list_attempt:
                try:
                    from tenant_owner_operational_alerts import dialog_list_failure
                    if dialog_list_failure(error):
                        _dialog_list_observer.submit(profile['tenant_id'], True, logger)
                except Exception:
                    logger.warning('CRM dialog list alert checkpoint unavailable')
            if dialog_history_attempt or dialog_operation_attempt:
                try:
                    from tenant_owner_operational_alerts import dialog_operation_failure
                    if dialog_operation_failure(error):
                        signal = dialog_operation_attempt or 'dialog_history'
                        _dialog_list_observer.submit(profile['tenant_id'], True, logger, signal)
                except Exception:
                    logger.warning('CRM dialog operation alert checkpoint unavailable')
            verified_error=scope_verified and (error.status==409 or
                resource=='history' and error.status==403 and request.headers.get('X-Dialog-Cache')=='1')
            return web.json_response({'success':False,'error':str(error),
                **({'keep_request':error.keep_request} if resource=='copilot' and type(getattr(error,'keep_request',None)) is bool else {}),
                **({'scope_verified':True} if verified_error else {})},status=error.status,headers=headers)
        except (TypeError,ValueError,KeyError):
            return web.json_response({'success':False,'error':'Некорректный запрос.'},status=400,headers=headers)
        except Exception as error:
            if dialog_list_attempt:
                try:
                    from tenant_owner_operational_alerts import dialog_list_failure
                    if dialog_list_failure(error):
                        _dialog_list_observer.submit(profile['tenant_id'], True, logger)
                except Exception:
                    logger.warning('CRM dialog list alert checkpoint unavailable')
            if dialog_history_attempt or dialog_operation_attempt:
                try:
                    from tenant_owner_operational_alerts import dialog_operation_failure
                    if dialog_operation_failure(error):
                        signal = dialog_operation_attempt or 'dialog_history'
                        _dialog_list_observer.submit(profile['tenant_id'], True, logger, signal)
                except Exception:
                    logger.warning('CRM dialog operation alert checkpoint unavailable')
            logger.exception('Operator dialog read failed')
            return web.json_response({'success':False,'error':'Диалоги временно недоступны.'},status=503,headers=headers)
        finally:
            if timing: timing.finish()
    return handle

