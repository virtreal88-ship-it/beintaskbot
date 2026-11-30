"""Same-origin support APIs; no CRM transport dependency."""
import asyncio
import json
from aiohttp import web
from worker_crm_capacity import CapacityUnavailable, WorkPool, dialog_revision_io, record_read_io, session_io
from tenant_ai_agents_api import _origin, _expected, _json_dumps
from tenant_linear_policy import TenantLinearError
from tenant_support_inbox_store import listing, list_dialog_cases, detail, create, update, delete, complete, attach_case_media, available_case_media, attach_case_messages, available_case_messages
from tenant_support_inbox_summary import regenerate


description_io=WorkPool('support-description',2,4,25,6000)


def handler(member_from_request, origin, logger, resource, *, message_updates=None):
    async def handle(request):
        headers = {'Cache-Control':'no-store'}
        scope_verified = False
        try:
            profile = await session_io.run(member_from_request, request)
            if not profile: raise TenantLinearError('Нет доступа.',403)
            if request.method=='GET':
                if resource=='tickets' and request.query.get('dialog_cases')=='1':
                    _expected(request.query,profile)
                    result=await record_read_io.run(list_dialog_cases,profile,request.query.get('channel_id'),
                        request.query.get('conversation_id'),request.query.get('lead_id'))
                elif resource=='ticket' and request.query.get('dialog_progress')=='1':
                    from tenant_support_dialog_progress import read_progress
                    _expected(request.query,profile)
                    result=await record_read_io.run(read_progress,profile,request.match_info['ticket_id'],
                        request.query.get('channel_id'),request.query.get('conversation_id'),request.query.get('lead_id'))
                elif resource=='tickets':
                    result = await record_read_io.run(listing,profile,request.query.get('status','unresolved'),request.query.get('assignee',''),request.query.get('offset',0),request.query.get('search',''),request.query.get('channel_id',''))
                elif resource=='consultation':
                    from tenant_internal_consultations import listing as consultation_listing
                    result=await record_read_io.run(consultation_listing,profile,request.query.get('case_id',''))
                elif resource=='consultation_group':
                    from tenant_consultation_group import read
                    result=await record_read_io.run(read,profile,request.match_info['consultation_id'])
                elif resource=='consultation_groups':
                    from tenant_consultation_group import destinations
                    result=await record_read_io.run(destinations,profile)
                elif resource=='ticket_attachments':
                    result=await record_read_io.run(available_case_media,profile,request.match_info['ticket_id'],request.query.get('before'))
                elif resource=='ticket_messages':
                    result=await record_read_io.run(available_case_messages,profile,request.match_info['ticket_id'],request.query.get('before'))
                elif resource in {'ticket_developer','ticket_developer_link'}:
                    from tenant_support_case_developer import read, link, select_recipient, watch, read_directory, read_workspace
                    query=request.query
                    _expected(query,profile)
                    key=request.match_info['ticket_id']
                    if resource=='ticket_developer_link':
                        result=await record_read_io.run(link,profile,key)
                    elif query.get('watch')=='1':
                        chat=query.get('chat_id')
                        revision_fields=('revision','directory_revision','company_revision','history_access_revision')
                        known=tuple(query.get(field) or None for field in revision_fields)
                        if any(value and len(value)>100 for value in known):
                            raise TenantLinearError('Некорректный запрос.',400)
                        initial=True
                        async def revision():
                            nonlocal initial
                            active=profile if initial else await session_io.run(member_from_request,request)
                            initial=False
                            if not active:raise TenantLinearError('Нет доступа.',403)
                            _expected(query,active)
                            return await dialog_revision_io.run(watch,active,key,chat)
                        result=await message_updates.read(profile,'',known,revision,revision_fields=revision_fields) if message_updates else await revision()
                    elif 'recipient_key' in query:
                        result=await record_read_io.run(select_recipient,profile,key,query['recipient_key'])
                    elif query.get('directory')=='1':
                        result=await record_read_io.run(read_directory,profile,key)
                    elif query.get('workspace')=='1':
                        result=await record_read_io.run(read_workspace,profile,key)
                    else:
                        result=await record_read_io.run(read,profile,key,query.get('before'),chat_id=query.get('chat_id'))
                elif resource=='ticket_recommendations':
                    from tenant_support_copilot import recommendations
                    result=await record_read_io.run(recommendations,profile,request.match_info['ticket_id'])
                elif resource=='sla_policy':
                    from tenant_support_copilot import read_sla_policy
                    result=await record_read_io.run(read_sla_policy,profile)
                elif resource=='ticket' and request.query.get('linked_dialogues')=='1':
                    from tenant_support_reply import linked_dialogues
                    _expected(request.query,profile)
                    result=await record_read_io.run(linked_dialogues,profile,request.match_info['ticket_id'])
                elif resource=='ticket' and request.query.get('reply_context')=='1':
                    from tenant_support_reply import context
                    _expected(request.query,profile)
                    result=await record_read_io.run(context,profile,request.match_info['ticket_id'])
                else:
                    options={}
                    if request.query.get('case_activity')=='1':
                        _expected(request.query,profile)
                        options['case_activity']=True
                    elif request.query.get('card_history')=='1':
                        options['card_history']=True
                        if request.query.get('compact_card')=='1':
                            _expected(request.query,profile)
                            options['compact_card']=True
                    if 'notification_id' in request.query:
                        fields=('notification_id','expected_tenant_id','expected_user_id')
                        if any(len(request.query.getall(key,[]))!=1 for key in fields):
                            raise TenantLinearError('notification_context_invalid',400)
                        _expected({key:request.query[key] for key in fields[1:]},profile)
                        from tenant_linear_policy import identifier
                        try:options['notification_id']=identifier(request.query['notification_id'])
                        except TenantLinearError:
                            raise TenantLinearError('notification_context_invalid',400) from None
                    result = await record_read_io.run(detail,profile,request.match_info['ticket_id'],request.query.get('before'),request.query.get('message_id'),**options)
            else:
                _origin(request,origin)
                if request.content_type!='application/json': raise TenantLinearError('Ожидается JSON.',415)
                if request.content_length is not None and request.content_length>20000: raise TenantLinearError('Слишком большой запрос.',413)
                raw = await request.read()
                if len(raw)>20000: raise TenantLinearError('Слишком большой запрос.',413)
                data = json.loads(raw)
                if not isinstance(data,dict): raise TenantLinearError('Некорректный запрос.')
                _expected(data,profile)
                scope_verified = True
                payload = {k:v for k,v in data.items() if k not in {'expected_tenant_id','expected_user_id'}}
                if resource=='complete' and request.method=='POST':
                    result = await asyncio.to_thread(complete,profile,payload)
                elif resource=='ticket_description' and request.method=='POST':
                    from tenant_operator_copilot import format_case_description
                    result=await description_io.run(format_case_description,profile,payload)
                elif resource=='saved_ticket_description' and request.method=='POST':
                    from tenant_operator_copilot import format_saved_case_description
                    result=await description_io.run(format_saved_case_description,profile,request.match_info['ticket_id'],payload)
                elif resource=='tickets' and request.method=='POST':
                    result = await asyncio.to_thread(create,profile,payload)
                elif resource in {'ticket_developer','ticket_developer_link'} and request.method=='POST':
                    from tenant_support_case_developer import chat_action, send, link
                    action=link if resource=='ticket_developer_link' else chat_action if 'action' in payload else send
                    result=await asyncio.to_thread(action,profile,request.match_info['ticket_id'],payload)
                    if message_updates and resource=='ticket_developer':
                        message_updates.publish(profile,'')
                elif resource=='ticket' and request.method=='PATCH':
                    result = await asyncio.to_thread(update,profile,request.match_info['ticket_id'],payload)
                elif resource=='ticket' and request.method=='DELETE' and not payload:
                    result = await asyncio.to_thread(delete,profile,request.match_info['ticket_id'])
                elif resource=='sla_policy' and request.method=='PUT':
                    from tenant_support_copilot import save_sla_policy
                    result=await asyncio.to_thread(save_sla_policy,profile,payload)
                elif resource=='ticket_attachments' and request.method=='POST' and set(payload)=={'message_ids'}:
                    result = await asyncio.to_thread(attach_case_media,profile,request.match_info['ticket_id'],payload['message_ids'])
                elif resource=='ticket_messages' and request.method=='POST' and set(payload)=={'message_ids'}:
                    result = await asyncio.to_thread(attach_case_messages,profile,request.match_info['ticket_id'],payload['message_ids'])
                elif resource=='summary' and request.method=='POST':
                    result = await asyncio.to_thread(regenerate,profile,request.match_info['ticket_id'],payload)
                elif resource=='consultation' and request.method=='POST':
                    from tenant_internal_consultations import create as create_consultation
                    result=await asyncio.to_thread(create_consultation,profile,payload)
                elif resource=='consultation_reply' and request.method=='POST':
                    from tenant_internal_consultations import reply
                    result=await asyncio.to_thread(reply,profile,request.match_info['consultation_id'],payload)
                elif resource=='consultation_group' and request.method=='POST':
                    from tenant_consultation_group import prepare,dispatch,save_draft
                    action=payload.pop('action',None);key=request.match_info['consultation_id']
                    if action=='prepare':result=await asyncio.to_thread(prepare,profile,key,payload)
                    elif action=='send' and set(payload)=={'request_id'}:result=await asyncio.to_thread(dispatch,profile,key,payload['request_id'])
                    elif action=='draft':result=await asyncio.to_thread(save_draft,profile,key,payload)
                    else:raise TenantLinearError('Некорректный запрос.',400)
                else: raise TenantLinearError('Метод не поддерживается.',405)
            return web.json_response({'success':True,'result':result},headers=headers,dumps=_json_dumps)
        except TenantLinearError as error:
            scoped_denial = scope_verified and error.status == 403 and resource in {'ticket_description', 'tickets'}
            return web.json_response({'success':False,'error':str(error),
                **({'scope_verified':True} if scoped_denial else {})},status=error.status,headers=headers)
        except (TypeError,ValueError,KeyError):
            return web.json_response({'success':False,'error':'Некорректный запрос.'},status=400,headers=headers)
        except Exception as error:
            if not isinstance(error, CapacityUnavailable):
                logger.exception('Support inbox request failed')
            return web.json_response({'success':False,'error':'Очередь обращений временно недоступна.'},status=503,headers=headers)
    return handle
