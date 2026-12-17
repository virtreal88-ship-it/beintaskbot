"""Exact external-route documents and one-hop contextual read authority.

Global lists and existing write policies are unchanged. Contextual reads never
become roots for a second hop. No sends, AI jobs or provider identity writes.
"""
import hashlib
import json
import uuid
from tenant_platform import _connect
from tenant_linear_policy import TenantLinearError
from tenant_crm_native_access import CRMAccessError, current_access, scoped_sql,require_local_relation
from tenant_policy import TenantPolicy
from tenant_crm_native_tasks import NativeTaskAccessError

KINDS={
 'deal':('saas_crm_native_deals','deals','archived_at',('id','title','pipeline_id','stage_id','contact_id','company_id','responsible_id','description')),
 'task':('saas_crm_native_tasks','tasks','archived_at',('id','text','deal_id','contact_id','responsible_id','status','due_at')),
 'contact':('saas_crm_native_contacts','customers','archived_at',('id','display_name','phone','email','company_id')),
 'company':('saas_crm_native_companies','companies','archived_at',('id','name','phone','email','description')),
 'ticket':('saas_support_tickets','support','deleted_at',('id','title','description','status','assigned_to','priority','next_steps','external_route_id')),
}
PLURALS={'deal':'deals','task':'tasks','contact':'contacts','company':'companies','ticket':'tickets'}


def ident(value):
    try:return str(uuid.UUID(str(value)))
    except (ValueError,TypeError):raise TenantLinearError('invalid_document_id',400) from None


def fetch_document(cur,tenant,kind,document_id):
    if kind not in KINDS:raise TenantLinearError('invalid_document_kind',400)
    table,_,deleted,_=KINDS[kind]
    cur.execute(f'SELECT * FROM {table} WHERE tenant_id=%s::uuid AND id=%s::uuid AND {deleted} IS NULL FOR SHARE',
      (tenant,ident(document_id)))
    row=cur.fetchone()
    if not row:raise TenantLinearError('document_unavailable',404)
    return dict(row)


def project_document(kind,row):
    return {**{k:row.get(k) for k in KINDS[kind][3]},'kind':kind,
      'actions':{'view':True,'update':False,'archive':False},'contextual_read_only':True}


def _principal(cur,profile,proof,*,update=False):
    if proof['provider']=='instagram':
        from tenant_instagram_work import principal,require_route
        tenant,actor,current=principal(cur,profile,'update' if update else 'view')
        from tenant_external_dialog_route import require_source
        require_source(current,proof)
        require_route(cur,current,proof['conversation_id'],proof['peer_id'],proof['generation'],update=update)
        return tenant,actor,current
    from tenant_scoped_access_store import read_access_profile
    from tenant_external_dialog_route import require_source
    tenant=ident(profile.get('tenant_id'));actor=int(profile['telegram_id'])
    from tenant_tiktok_source import policy_key
    # Match source grant mutation's policy -> member lock order. Re-read the
    # profile after locking, so a completed revocation cannot authorize a write.
    cur.execute('SELECT policy_key FROM saas_tenant_workflow_policies WHERE tenant_id=%s::uuid AND policy_key=%s FOR SHARE',
      (tenant,policy_key(proof['channel_id'])))
    cur.fetchall()
    current=read_access_profile(cur,tenant,actor,lock=True)
    if not current or current.get('active') is not True or current.get('tenant_status')!='active':
        raise TenantLinearError('external_access_revoked',403)
    require_source(current,proof)
    return tenant,actor,current


def _independent(cur,tenant,actor,kind,document_id):
    row=fetch_document(cur,tenant,kind,document_id)
    if kind=='ticket':
        from tenant_support_access import require
        require(cur,{'tenant_id':tenant,'telegram_id':actor},document_id)
    elif kind=='task':
        from tenant_crm_native_tasks import _tenant,_profiles,_row,task_access_allowed
        profile=_profiles(cur,tenant,_tenant(cur,tenant),[actor])[actor]
        if not task_access_allowed(TenantPolicy(profile),_row(cur,tenant,document_id),actor,'view'):
            raise TenantLinearError('document_unavailable',404)
    else:
        table,module,deleted,_=KINDS[kind]
        profile=current_access(cur,tenant,actor,module,'view')
        where,args=scoped_sql(profile,module,'view','r')
        cur.execute(f'SELECT 1 FROM {table} r WHERE r.tenant_id=%s::uuid AND r.id=%s::uuid AND r.{deleted} IS NULL AND ({where})',
          [tenant,document_id,*args])
        if not cur.fetchone():raise TenantLinearError('document_unavailable',404)
    return row


def _route(cur,tenant,proof,expected=None):
    # A new generation/peer receives a distinct origin; old documents cannot
    # silently cross a reconnect. An old revision never authorizes mutation.
    revision=proof['source_revision']
    if expected is not None and expected!=revision:raise TenantLinearError('external_route_changed',409)
    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s,0))',
      ('external-documents:'+tenant+':'+proof['provider']+':'+proof['channel_id']+':'+proof['conversation_id'],))
    cur.execute('''INSERT INTO saas_external_dialog_routes
      (tenant_id,id,provider,account_id,thread_id,peer_id,source_revision,confirmed_phone)
      VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s,%s,%s)
      ON CONFLICT(tenant_id,provider,account_id,thread_id,source_revision) DO UPDATE
        SET confirmed_phone=EXCLUDED.confirmed_phone RETURNING id''',
      (tenant,str(uuid.uuid4()),proof['provider'],proof['channel_id'],proof['conversation_id'],proof['peer_id'],revision,proof['confirmed_phone']))
    return str(cur.fetchone()['id'])


def _references(cur,tenant,route_id):
    cur.execute('SELECT kind,id::text AS id FROM saas_external_dialog_documents WHERE tenant_id=%s::uuid AND route_id=%s::uuid ORDER BY kind,id',(tenant,route_id))
    return [(r['kind'],r['id']) for r in cur.fetchall()]


def _tiktok_created_events(cur,tenant,actor,proof,route_id):
    """Project generic creation receipts only for documents readable by this actor."""
    events=[];seen=set()
    cur.execute("SELECT to_regclass('saas_crm_native_tasks') IS NOT NULL AS ready")
    if cur.fetchone()['ready']:
        cur.execute("""SELECT id::text AS id,created_at FROM saas_crm_native_tasks
            WHERE tenant_id=%s::uuid AND archived_at IS NULL
              AND origin->>'kind'='dialog' AND origin->>'provider'='tiktok'
              AND origin->>'channel_id'=%s AND origin->>'conversation_id'=%s
              AND origin->>'source_revision'=%s
            ORDER BY created_at,id LIMIT 40""",
            (tenant,proof['channel_id'],proof['conversation_id'],proof['source_revision']))
        for row in cur.fetchall():
            try:_independent(cur,tenant,actor,'task',row['id'])
            except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as exc:
                if exc.status not in (403,404):raise
                continue
            seen.add(('task',row['id']))
            events.append({'id':'crm-task:'+row['id'],'kind':'crm_task_created','at':row['created_at'].isoformat()})
    cur.execute("""SELECT to_regclass('saas_external_document_requests') IS NOT NULL AS requests,
                          to_regclass('saas_external_dialog_documents') IS NOT NULL AS documents""")
    schema=cur.fetchone()
    if schema['requests'] and schema['documents']:
        cur.execute("""SELECT r.kind,r.document_id::text AS id,d.created_at
            FROM saas_external_document_requests r JOIN saas_external_dialog_documents d
              ON (d.tenant_id,d.route_id,d.kind,d.id)=(r.tenant_id,r.route_id,r.kind,r.document_id)
            WHERE r.tenant_id=%s::uuid AND r.route_id=%s::uuid AND r.kind=ANY(%s::text[])
            ORDER BY d.created_at,r.document_id LIMIT 40""",(tenant,route_id,['task','deal']))
        for row in cur.fetchall():
            key=(row['kind'],row['id'])
            if key in seen:continue
            try:_independent(cur,tenant,actor,*key)
            except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as exc:
                if exc.status not in (403,404):raise
                continue
            events.append({'id':'crm-'+row['kind']+':'+row['id'],
                'kind':'crm_'+row['kind']+'_created','at':row['created_at'].isoformat()})
    return events


def _link(cur,tenant,actor,route_id,ref,others=()):
    kind,document_id=ref
    fetch_document(cur,tenant,kind,document_id)
    cur.execute('''INSERT INTO saas_external_dialog_documents(tenant_id,route_id,kind,id,created_by)
      VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s) ON CONFLICT DO NOTHING''',(tenant,route_id,kind,document_id,actor))
    for other in others:
        if ref==other:continue
        left,right=sorted([ref,other])
        cur.execute('''INSERT INTO saas_external_document_edges(tenant_id,route_id,left_kind,left_id,right_kind,right_id)
          VALUES(%s::uuid,%s::uuid,%s,%s::uuid,%s,%s::uuid) ON CONFLICT DO NOTHING''',(tenant,route_id,*left,*right))


def admit_task_route(cur,tenant,actor,proof):
    _principal(cur,{'tenant_id':tenant,'telegram_id':actor},proof,update=True)
    return _route(cur,tenant,proof)


def link_route_task(cur,tenant,actor,route_id,task_id):
    _link(cur,tenant,actor,route_id,('task',task_id))


def _neighbors(cur,tenant,route_id,root):
    kind,document_id=root
    cur.execute('''SELECT left_kind,left_id::text AS left_id,right_kind,right_id::text AS right_id
      FROM saas_external_document_edges WHERE tenant_id=%s::uuid AND route_id=%s::uuid
      AND ((left_kind=%s AND left_id=%s::uuid) OR (right_kind=%s AND right_id=%s::uuid))''',
      (tenant,route_id,kind,document_id,kind,document_id))
    refs=set()
    for edge in cur.fetchall():
        left=(edge['left_kind'],edge['left_id']);right=(edge['right_kind'],edge['right_id'])
        refs.add(right if left==root else left)
    # Existing native FKs are immediate relations, never a recursive traversal.
    row=fetch_document(cur,tenant,kind,document_id)
    for target,column in [('deal','deal_id'),('contact','contact_id'),('company','company_id')]:
        if row.get(column):refs.add((target,str(row[column])))
    return refs


def _confirmed_contact(cur, tenant, actor, phone, route_id):
    if not phone:
        return None
    # Detect ambiguity before filtering by employee scope.
    cur.execute("""SELECT id::text AS id FROM saas_crm_native_contacts
        WHERE tenant_id=%s::uuid AND archived_at IS NULL AND phone IS NOT NULL
          AND regexp_replace(phone,'[^0-9]','','g')=%s
        ORDER BY id LIMIT 2""", (tenant, phone[1:]))
    rows = cur.fetchall()
    if len(rows) == 1:
        ref = ('contact', rows[0]['id'])
        cur.execute("""SELECT 1 FROM saas_external_dialog_documents
            WHERE tenant_id=%s::uuid AND kind='contact' AND id=%s::uuid
              AND route_id<>%s::uuid LIMIT 1""", (tenant, ref[1], route_id))
        if cur.fetchone():
            return None
        try:
            _independent(cur, tenant, actor, *ref)
        except (CRMAccessError, TenantLinearError) as exc:
            if exc.status not in (403, 404):
                raise
        else:
            return ref
    return None


def _whatsapp(cur,tenant,profile,phone):
    if not phone:return []
    from tenant_operator_access import access,assert_route
    from tenant_connect_direct_identity import verified_phone_jid
    from tenant_connect_identity import conflicted
    try:_,_,policy=access(cur,profile,'dialogs')
    except TenantLinearError:return []
    cur.execute('''SELECT c.connect_channel_id::text AS channel,c.conversation_id,c.lead_id
      FROM saas_connect_conversations c JOIN saas_connect_channels ch USING(tenant_id,connect_channel_id)
      WHERE c.tenant_id=%s::uuid AND ch.active AND COALESCE(c.conversation_kind,'')<>'group'
      AND (split_part(c.conversation_id,'@',1)=%s OR EXISTS(
        SELECT 1 FROM saas_connect_direct_identities i WHERE i.tenant_id=c.tenant_id
          AND i.connect_channel_id=c.connect_channel_id AND i.canonical_conversation_id=c.conversation_id
          AND split_part(i.identity_key,'@',1)=%s)) ORDER BY c.connect_channel_id,c.conversation_id LIMIT 26''',
      (tenant,phone[1:],phone[1:]))
    rows=cur.fetchall()
    if len(rows)>25:return []
    result=[]
    for row in rows:
        if conflicted(cur,tenant,row['channel'],row['conversation_id']):continue
        if verified_phone_jid(cur,tenant,row['channel'],row['conversation_id']).split('@',1)[0]!=phone[1:]:continue
        try:assert_route(cur,tenant,policy,'connect',row['conversation_id'],row['channel'],row['lead_id'])
        except TenantLinearError:continue
        result.append({'provider':'connect','channel_id':row['channel'],'conversation_id':row['conversation_id'],'lead_id':row['lead_id'],'relation':'verified_phone'})
    return result


def operate(profile,proof,data,*,zernio=False):
    from tenant_ai_agents_schema import ensure_schema
    with _connect() as conn:
        ensure_schema(conn)
        with conn.cursor() as cur:
            action=data.get('action','list')
            ig=proof['provider']=='instagram'
            writing=action in ('set_phone','create','link','unlink','comment')
            if action=='create' and data.get('kind') in ('deal','contact'):
                # These native writers take the tenant admission lock. Acquire it
                # before the profile SHARE and route locks, as their standalone entry points do.
                from tenant_crm_scalar_store import lock_admission
                lock_admission(cur,ident(profile['tenant_id']),int(profile['telegram_id']))
            if zernio:
                from tenant_zernio_task_origin import authorize
                if action in ('notes','comment'):
                    proof=authorize(cur,profile,proof,write=writing,internal_comment=True)
                else:
                    proof=authorize(cur,profile,proof,write=writing)
                tenant,actor,current=ident(profile['tenant_id']),int(profile['telegram_id']),profile
            else:
                tenant,actor,current=_principal(cur,profile,proof,update=writing)
            if ig and writing and data.get('expected_route_revision')!=proof['source_revision']:
                raise TenantLinearError('external_route_changed',409)
            route_id=_route(cur,tenant,proof,data.get('expected_route_revision'))
            if ig and action in ('phone','set_phone'):
                from tenant_external_dialog_phone import phone_info
                result=phone_info(cur,tenant,actor,route_id,proof,data)
                conn.commit()
                return result
            if ig and action=='search':
                return _search(cur,tenant,actor,data,proof)
            if action in {'notes','comment'}:
                if ig:raise TenantLinearError('use_instagram_work_comments',400)
                from tenant_dialog_internal_comments import MAX_LENGTH, PAGE_LIMIT, _event, save_authorized
                from tenant_tiktok_source import source_access
                keys=(tenant,proof['provider'],route_id,proof['conversation_id'],0)
                if action=='comment':
                    if not zernio and not source_access(current,'update'):
                        raise TenantLinearError('comment_forbidden',403)
                    if data.get('expected_route_revision')!=proof['source_revision']:
                        raise TenantLinearError('external_route_changed',409)
                    note=(data.get('fields') or {}).get('note')
                    if not isinstance(note,str) or not 0<len(note.strip())<=MAX_LENGTH or chr(0) in note or any(0xD800<=ord(c)<=0xDFFF for c in note):
                        raise TenantLinearError('invalid_comment',400)
                    save_authorized(cur,keys,ident(data.get('request_id')),actor,current.get('display_name') or '',note.strip())
                cur.execute("""SELECT id,author_name,note,created_at FROM saas_dialog_internal_comments
                    WHERE tenant_id=%s::uuid AND provider=%s AND channel_id=%s AND conversation_id=%s AND lead_id=%s
                    ORDER BY created_at DESC,id DESC LIMIT %s""", (*keys,PAGE_LIMIT))
                notes=[_event(row) for row in reversed(cur.fetchall())]
                system_events=_tiktok_created_events(cur,tenant,actor,proof,route_id) if zernio else []
                if zernio:
                    from tenant_zernio_webhook import configured_receiver
                    from tenant_zernio_automatic_queue import TABLE
                    receiver=configured_receiver()
                    cur.execute("SELECT EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid=to_regclass(%s) AND attname='timeline_event' AND NOT attisdropped) AS ready",(TABLE,))
                    if receiver and cur.fetchone()['ready']:
                        cur.execute(f'''SELECT request_id::text AS id,timeline_event FROM {TABLE}
                            WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND incarnation=%s::uuid
                              AND account_id=%s AND conversation_id=%s AND timeline_event IS NOT NULL
                            ORDER BY created_at DESC LIMIT 40''',
                            (*receiver.scope,receiver.account_id,proof['conversation_id']))
                        system_events.extend({'id':'ai-trigger:'+row['id'],'kind':'ai_dialog_transferred',
                                              **row['timeline_event']} for row in cur.fetchall())
                conn.commit()
                return {'notes':notes,'system_events':system_events,'route_revision':proof['source_revision'],
                        'can_comment':proof.get('can_comment',False) if zernio else source_access(current,'update')}
            explicit_refs=_references(cur,tenant,route_id)
            refs=list(explicit_refs)
            match=_confirmed_contact(cur,tenant,actor,proof['confirmed_phone'],route_id)
            if match and match not in refs and not any(kind=='contact' for kind,_ in refs):
                refs.append(match)
            root=data.get('parent_document')
            if root:
                if not isinstance(root,dict) or set(root)!={'kind','id'}:raise TenantLinearError('invalid_parent_document',400)
                root=(root['kind'],ident(root['id']))
                if root not in explicit_refs:raise TenantLinearError('document_not_linked_to_route',404)
                _independent(cur,tenant,actor,*root) # Contextual children never authorize another hop.
            if action=='list':
                available=_neighbors(cur,tenant,route_id,root)|{root} if root else set(refs)
                documents={plural:[] for plural in PLURALS.values()}
                offset=data.get('offset',0);limit=data.get('limit',25)
                if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=25:raise TenantLinearError('invalid_page',400)
                ordered=sorted(available);page=ordered[offset:offset+limit]
                for kind,document_id in page:
                    try:
                        if zernio:
                            if kind not in ('task','deal'):continue
                            row=_independent(cur,tenant,actor,kind,document_id)
                        else:
                            row=fetch_document(cur,tenant,kind,document_id)
                    except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as exc:
                        if not zernio and not isinstance(exc,TenantLinearError) or zernio and exc.status not in (403,404):
                            raise
                        continue
                    documents[PLURALS[kind]].append(project_document(kind,row))
                result={'documents':documents,'route_revision':proof['source_revision'],
                  'next_offset':offset+limit if offset+limit<len(ordered) else None,
                  'whatsapp':_whatsapp(cur,tenant,current,proof['confirmed_phone'])}
                if ig:
                    from tenant_instagram_source import allowed
                    from tenant_instagram_work import require_route
                    editable=allowed(current,'update')
                    if editable:
                        try:require_route(cur,current,proof['conversation_id'],proof['peer_id'],proof['generation'],update=True)
                        except TenantLinearError as exc:
                            if exc.status not in (403,404,409):raise
                            editable=False
                    result['can_manage']=editable
                    result['create_kinds']=[k for k,(_,module,_,_) in KINDS.items()
                        if editable and TenantPolicy(current).allows_action(module,'create')]
                    if editable and not root and not offset:
                        result['suggested_deals']=_suggested_deals(cur,tenant,actor,explicit_refs)
            elif action=='read':
                ref=(data.get('kind'),ident(data.get('id')))
                allowed=_neighbors(cur,tenant,route_id,root)|{root} if root else set(refs)
                if ref not in allowed:raise TenantLinearError('document_not_directly_related',404)
                document=project_document(ref[0],fetch_document(cur,tenant,*ref))
                try:
                    _independent(cur,tenant,actor,*ref)
                except (TenantLinearError,CRMAccessError,NativeTaskAccessError) as exc:
                    if exc.status not in (403,404):
                        raise
                else:
                    document['native_card_available']=True
                result={'document':document}
            elif action=='link' or ig and action=='unlink':
                ref=(data.get('kind'),ident(data.get('id')))
                # Explicit linking changes only a local relation; require target U.
                _independent(cur,tenant,actor,*ref)
                from tenant_tiktok_source import source_access
                if not ig and not source_access(current,'update'):raise TenantLinearError('document_link_forbidden',403)
                if ref[0]=='ticket':
                    from tenant_support_access import require
                    require(cur,profile,ref[1],'update',lock=True)
                elif ref[0]=='task':
                    from tenant_crm_native_tasks import _tenant,_profiles,_row,task_access_allowed
                    task_profile=_profiles(cur,tenant,_tenant(cur,tenant),[actor],lock=True)[actor]
                    if not task_access_allowed(TenantPolicy(task_profile),_row(cur,tenant,ref[1]),actor,'update'):
                        raise TenantLinearError('document_link_forbidden',403)
                else:
                    from tenant_crm_native_access import locked_resource
                    edit=current_access(cur,tenant,actor,KINDS[ref[0]][1],'update')
                    if not locked_resource(cur,edit,KINDS[ref[0]][1],'update',KINDS[ref[0]][0],tenant,ref[1]):
                        raise TenantLinearError('document_link_forbidden',403)
                if action=='unlink':
                    if ref[0] not in ('company','contact','deal'):raise TenantLinearError('invalid_document_kind',400)
                    cur.execute('''DELETE FROM saas_external_document_edges WHERE tenant_id=%s AND route_id=%s
                        AND ((left_kind=%s AND left_id=%s) OR (right_kind=%s AND right_id=%s))''',
                        (tenant,route_id,*ref,*ref))
                    cur.execute('''DELETE FROM saas_external_dialog_documents WHERE tenant_id=%s AND route_id=%s
                        AND kind=%s AND id=%s''',(tenant,route_id,*ref))
                else:
                    _link(cur,tenant,actor,route_id,ref,[root] if root else [])
                result={'id':ref[1],'kind':ref[0],'linked':action=='link'}
            elif action=='create':
                if data.get('expected_route_revision') is None:raise TenantLinearError('route_revision_required',409)
                request_id=ident(data.get('request_id'));kind=data.get('kind');fields=data.get('fields',{})
                if kind not in KINDS or not isinstance(fields,dict):raise TenantLinearError('invalid_create',400)
                from tenant_crm_native_access import authorize_create
                if kind=='ticket':
                    from tenant_support_access import require_create
                    require_create(cur,profile)
                else:
                    create_profile=current_access(cur,tenant,actor,KINDS[kind][1],'create')
                    authorize_create(cur,create_profile,KINDS[kind][1],tenant,actor)
                digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
                cur.execute('SELECT * FROM saas_external_document_requests WHERE tenant_id=%s::uuid AND actor_id=%s AND request_id=%s::uuid FOR UPDATE',(tenant,actor,request_id))
                replay=cur.fetchone()
                if replay:
                    if str(replay['route_id'])!=route_id or replay['input_hash']!=digest:raise TenantLinearError('request_id_conflict',409)
                    result={'id':str(replay['document_id']),'kind':replay['kind'],'created':False}
                else:
                    if kind=='ticket':
                        from tenant_support_dialog_company import require_external
                        require_external(cur,tenant,current,proof,route_id)
                    row=_create(conn,cur,tenant,actor,current,kind,fields,request_id,route_id,proof)
                    document_id=str(row['id'])
                    _link(cur,tenant,actor,route_id,(kind,document_id),explicit_refs)
                    if not zernio:
                        _inherit(cur,tenant,kind,document_id,refs,allow_route_links_only=ig)
                    cur.execute('INSERT INTO saas_external_document_requests(tenant_id,actor_id,request_id,route_id,input_hash,kind,document_id) VALUES(%s::uuid,%s,%s::uuid,%s::uuid,%s,%s,%s::uuid)',(tenant,actor,request_id,route_id,digest,kind,document_id))
                    result={'id':document_id,'kind':kind,'created':True,'route_revision':proof['source_revision']}
            else:raise TenantLinearError('invalid_document_action',400)
            if action in {'create','link','unlink'}:
                from tenant_ai_agents_store import _audit
                _audit(cur,tenant,actor,'external_document_'+action,'external_dialog',route_id,{'kind':result['kind'],'id':result['id']})
        conn.commit()
        return result


def _suggested_deals(cur,tenant,actor,refs):
    contacts=[record for kind,record in refs if kind=='contact']
    companies=[record for kind,record in refs if kind=='company']
    if not (contacts or companies):
        return []
    try:
        view=current_access(cur,tenant,actor,'deals','view')
        edit=current_access(cur,tenant,actor,'deals','update')
    except CRMAccessError as error:
        if error.status not in (403,404):raise
        return []
    visible,view_args=scoped_sql(view,'deals','view','r')
    editable,edit_args=scoped_sql(edit,'deals','update','r')
    cur.execute(f'''SELECT r.id::text AS id,r.title AS label FROM saas_crm_native_deals r
        WHERE r.tenant_id=%s AND r.archived_at IS NULL
        AND (r.contact_id=ANY(%s::uuid[]) OR r.company_id=ANY(%s::uuid[]))
        AND NOT (r.id=ANY(%s::uuid[])) AND ({visible}) AND ({editable})
        ORDER BY r.title,r.id LIMIT 25''',[tenant,contacts,companies,[v for k,v in refs if k=='deal'],*view_args,*edit_args])
    return [dict(row) for row in cur.fetchall()]


def _search(cur,tenant,actor,data,proof):
    kind=data.get('kind')
    if kind not in ('company','contact','deal'):
        raise TenantLinearError('invalid_document_kind',400)
    fields=data.get('fields')
    if not isinstance(fields,dict) or set(fields)!={'query'} or not isinstance(fields['query'],str):
        raise TenantLinearError('invalid_search',400)
    query=fields['query'].strip()
    if not 2<=len(query)<=100:raise TenantLinearError('invalid_search',400)
    table,module,deleted,_=KINDS[kind]
    title={'contact':'display_name','company':'name','deal':'title'}[kind]
    view=current_access(cur,tenant,actor,module,'view')
    edit=current_access(cur,tenant,actor,module,'update')
    read_filter,read_args=scoped_sql(view,module,'view','r')
    edit_filter,edit_args=scoped_sql(edit,module,'update','r')
    needle='%'+query.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    predicate=f'r.{title} ILIKE %s'
    args=[needle]
    if kind=='contact':
        from tenant_external_dialog_phone import normalize
        try:number=normalize(query)
        except TenantLinearError:number=''
        if number:
            predicate+=" OR regexp_replace(r.phone,'[^0-9]','','g')=ANY(%s::text[])"
            digits=number[1:]
            args.append([digits,digits[3:],'0'+digits[3:]] if digits.startswith('994') and len(digits)==12 else [digits])
    cur.execute(f'''SELECT r.id::text AS id,r.{title} AS label FROM {table} r
        WHERE r.tenant_id=%s AND r.{deleted} IS NULL AND ({read_filter}) AND ({edit_filter})
        AND ({predicate}) ORDER BY r.{title},r.id LIMIT 25''',[tenant,*read_args,*edit_args,*args])
    return {'items':[dict(row) for row in cur.fetchall()],'route_revision':proof['source_revision']}


def _create(conn,cur,tenant,actor,profile,kind,fields,request_id,route_id,proof):
    phone=proof['confirmed_phone']
    allowed={
      'contact':{'name','email'},'company':{'name','email','description','responsible_id'},
      'deal':{'title','pipeline_id','stage_id','description','responsible_id'},
      'task':{'deal_id','text','responsible_id','due_at'},'ticket':{'title','description','next_steps','priority'}}
    if proof['provider']=='instagram':allowed['contact'].add('dialog_phone')
    if set(fields)-allowed[kind]:raise TenantLinearError('invalid_document_fields',400)
    common={'actor_id':actor,'connection':conn}
    if kind=='contact':
        from tenant_crm_native_contacts import create_contact
        if proof['provider']=='instagram' and 'dialog_phone' in fields:
            fields=dict(fields)
            phone=fields.pop('dialog_phone')
            cur.execute('''SELECT phone FROM saas_external_dialog_phones WHERE tenant_id=%s AND route_id=%s
                AND phone<>'' AND phone=%s FOR SHARE''',(tenant,route_id,phone))
            if not cur.fetchone():raise TenantLinearError('phone_changed',409)
        return create_contact(tenant,contact_id=request_id,phone=phone,**fields,**common)
    if kind=='company':
        from tenant_crm_native_companies import create_company
        return create_company(tenant,company_id=request_id,**fields,**common)
    if kind=='deal':
        from tenant_crm_native_deals import create_deal
        return create_deal(tenant,deal_id=request_id,dialog_phone=phone,**fields,**common)
    if kind=='task':
        from tenant_crm_native_tasks import create_task
        # A forged foreign or unrelated deal id must not expand this route.
        if fields.get('deal_id') and ('deal',str(fields['deal_id'])) not in _references(cur,tenant,route_id):raise TenantLinearError('task_deal_not_in_route',404)
        if not fields.get('deal_id'):
            common.update(origin={'kind':'dialog','provider':proof['provider'],'channel_id':proof['channel_id'],
                                  'conversation_id':proof['conversation_id']},route_proof=proof)
            if proof['provider']=='instagram':
                common['origin']['source_revision']=proof['source_revision']
        return create_task(tenant,created_by=actor,idempotency_key=request_id,**{'deal_id':None,**fields},**common)
    from tenant_support_inbox_store import create_external_in_transaction
    return create_external_in_transaction(cur,{'tenant_id':tenant,'telegram_id':actor},route_id,fields,request_id)


def _inherit(cur,tenant,kind,document_id,refs,*,allow_route_links_only=False):
    # Deterministic exact-route inheritance only. Ambiguous alternatives stay
    # as explicit graph relations; no guessed FK or phone ownership is written.
    if kind not in {'contact','deal'}:return
    table=KINDS[kind][0]
    for target,column in [('contact','contact_id'),('company','company_id')]:
        if kind=='contact' and target=='contact':continue
        choices={ident for k,ident in refs if k==target}
        if len(choices)!=1:continue
        target_id=next(iter(choices));fetch_document(cur,tenant,target,target_id)
        try:
            require_local_relation(cur,tenant,kind)
        except CRMAccessError as error:
            # The exact Instagram document edges were saved by _link. An
            # unsupported outbound FK sync must not undo that local workflow.
            if allow_route_links_only and error.code=='scoped_relation_sync_not_configured':
                return
            raise
        cur.execute(f'UPDATE {table} SET {column}=%s::uuid WHERE tenant_id=%s::uuid AND id=%s::uuid AND {column} IS NULL',(target_id,tenant,document_id))
