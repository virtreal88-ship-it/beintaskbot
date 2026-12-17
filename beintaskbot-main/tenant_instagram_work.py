"""CRM ownership for exact Instagram Direct routes. Provider history stays on the gateway."""
import hashlib
import json
import re
import time
from uuid import UUID

from tenant_dialog_internal_comments import MAX_LENGTH, PAGE_LIMIT, save_authorized
from tenant_dialog_presence import is_online, is_transfer_online
from tenant_instagram_source import allowed, source_for
from tenant_linear_policy import TenantLinearError
from tenant_platform_core import _connect
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


def provision_schema(cur):
    from tenant_dialog_internal_comments import provision_schema as provision_comments
    provision_comments(cur)
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_dialog_work (
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id), source_id uuid NOT NULL,
        thread text NOT NULL, source_revision text NOT NULL,
        state text NOT NULL CHECK(state IN ('waiting','accepted','closed')),
        operator_id bigint, revision bigint NOT NULL,
        closed_us bigint, marked_message text, closed_message text,
        PRIMARY KEY(tenant_id,source_id,thread,source_revision),
        FOREIGN KEY(tenant_id,operator_id) REFERENCES saas_tenant_members(tenant_id,telegram_id),
        CHECK ((state='waiting')=(operator_id IS NULL))
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_dialog_events (
        tenant_id uuid NOT NULL, source_id uuid NOT NULL, thread text NOT NULL,
        source_revision text NOT NULL, id uuid NOT NULL, action text NOT NULL,
        actor_id bigint, target_id bigint, input_hash text, revision bigint NOT NULL,
        created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
        PRIMARY KEY(tenant_id,id), UNIQUE(tenant_id,source_id,thread,source_revision,revision),
        FOREIGN KEY(tenant_id,source_id,thread,source_revision)
            REFERENCES saas_instagram_dialog_work(tenant_id,source_id,thread,source_revision)
    )""")
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_instagram_queue_revision (
        tenant_id uuid NOT NULL REFERENCES saas_tenants(id) ON DELETE CASCADE,
        source_id uuid NOT NULL, revision uuid NOT NULL,
        PRIMARY KEY(tenant_id,source_id)
    )""")


def principal(cur, profile, action='view'):
    tenant = str(UUID(str(profile['tenant_id'])))
    actor = int(profile['telegram_id'])
    source = source_for(tenant)
    if not source:
        raise TenantLinearError('source_unavailable',404)
    # Source configuration rewrites this same policy row under FOR UPDATE.
    cur.execute("""SELECT policy_key FROM saas_tenant_workflow_policies
        WHERE tenant_id=%s AND policy_key=%s FOR SHARE""",(tenant,'instagram_dialog_source_'+source))
    cur.fetchall()
    current = read_access_profile(cur,tenant,actor,lock=True)
    if not allowed(current,action):
        raise TenantLinearError('source_unavailable',404)
    return tenant,actor,current


def source_revision(source, generation, peer, *, unidentified=False):
    if not (isinstance(generation,str) and re.fullmatch(r'[0-9a-f]{32}',generation)
            and (unidentified and peer is None or isinstance(peer,str) and re.fullmatch(r'[0-9]{1,32}',peer))):
        raise TenantLinearError('external_route_unproven',409)
    encoded = json.dumps(['instagram',source,generation,peer],separators=(',',':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def route_key(current, thread, peer, generation):
    source = source_for(current['tenant_id'])
    if not source or not isinstance(thread,str) or not 1<=len(thread)<=512 or any(ord(c)<33 for c in thread):
        raise TenantLinearError('external_route_unproven',409)
    return str(current['tenant_id']),source,thread,source_revision(source,generation,peer)


MATCH = "w.tenant_id=%s AND w.source_id=%s AND w.thread=%s AND w.source_revision=%s"
WORK = """SELECT w.*,m.display_name AS employee_name FROM saas_instagram_dialog_work w
    LEFT JOIN saas_tenant_members m ON m.tenant_id=w.tenant_id AND m.telegram_id=w.operator_id"""


def after_close(at,close,*,first_seen=None):
    if close is None:
        return True
    return type(at) is int and (at>close or (at//1_000_000==close//1_000_000
        and type(first_seen) is int and first_seen>close))


def last_close_us(cur,key):
    cur.execute('''SELECT floor(extract(epoch FROM created_at)*1000000)::bigint AS at_us
        FROM saas_instagram_dialog_events WHERE tenant_id=%s AND source_id=%s AND thread=%s
        AND source_revision=%s AND action='close' ORDER BY revision DESC LIMIT 1''',key)
    return (cur.fetchone() or {}).get('at_us')


def _read_locked(cur,key):
    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                ('instagram-work:'+json.dumps(key,separators=(',',':')),))
    cur.execute(WORK+" WHERE "+MATCH,key)
    return cur.fetchone() or {}


def _visible(current,w):
    from tenant_dialog_lifecycle import is_shared_archive
    return (not w.get('operator_id') or str(w['operator_id'])==str(current['telegram_id'])
            or current.get('role')=='owner' or is_shared_archive(w,current['telegram_id'])
            or TenantPolicy(current).action_scope('dialogs','view')=='all')


def _writable(current,w):
    return allowed(current,'update') and (not w.get('operator_id') or str(w['operator_id'])==str(current['telegram_id']))


def require_route(cur,current,thread,peer,generation,*,update=False):
    key=route_key(current,thread,peer,generation)
    w=_read_locked(cur,key)
    if not _visible(current,w) or update and not _writable(current,w):
        raise TenantLinearError('dialog_unavailable',404)
    return w


def _change(cur,key,w,action,actor,operator,request_id,digest,incoming):
    from uuid import uuid4
    state = {'accept':'accepted','start':'accepted','transfer':w.get('state'),'takeover':'accepted',
             'close':'closed','reopen':'waiting','dismiss':'accepted','resume_ai':w.get('state')}[action]
    revision = w.get('revision',0)+1
    marked = incoming if action=='dismiss' else w.get('marked_message') if action in {'transfer','resume_ai'} else None
    cur.execute("""INSERT INTO saas_instagram_dialog_work AS w
        (tenant_id,source_id,thread,source_revision,state,operator_id,revision,closed_us,marked_message,closed_message)
        VALUES(%s,%s,%s,%s,%s,%s,%s,
            CASE WHEN %s THEN floor(extract(epoch FROM clock_timestamp())*1000000)::bigint ELSE %s::bigint END,%s,%s)
        ON CONFLICT(tenant_id,source_id,thread,source_revision) DO UPDATE SET
        state=excluded.state,operator_id=excluded.operator_id,revision=excluded.revision,
        closed_us=excluded.closed_us,marked_message=excluded.marked_message,closed_message=excluded.closed_message
        RETURNING *""",(*key,state,operator,revision,action=='close',
                        w.get('closed_us') if state=='closed' else None,marked,
                        incoming if action=='close' else w.get('closed_message') if state=='closed' else None))
    result=cur.fetchone()
    cur.execute("""INSERT INTO saas_instagram_dialog_events
        (tenant_id,source_id,thread,source_revision,id,action,actor_id,target_id,input_hash,revision)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (*key,request_id or str(uuid4()),action,actor,operator if action=='transfer' else None,digest,revision))
    from tenant_ai_agents_store import _audit
    details={'provider':'instagram','channel_id':key[1],'conversation_id':key[2],
             'source_revision':key[3],'operator_id':operator,'revision':revision}
    if action=='dismiss':
        details.update(message_id=incoming,counts_as_missed=False)
    _audit(cur,key[0],actor,'dialog_no_reply' if action=='dismiss' else 'dialog_'+action,
           'instagram_dialog',key[2],details)
    return result


def _should_reopen(w,dialog):
    if w.get('state')!='closed' or not dialog.get('last_incoming') or dialog['last_incoming']==w.get('closed_message'):
        return False
    closed=w['closed_us']
    at=dialog.get('incoming_at') or 0
    # Meta often supplies whole seconds. The immutable first observation tells
    # a new ID in the close-second from a replay already present at close.
    return (at>closed or at//1_000_000==closed//1_000_000 and
            (dialog.get('incoming_first_seen_us') or 0)>closed)


def _unidentified(current,generation):
    if current.get('role')!='owner':
        raise TenantLinearError('dialog_unavailable',404)
    revision=source_revision(source_for(current['tenant_id']),generation,None,unidentified=True)
    return {'read_only':True,'can_reply':False,'can_comment':False,'send_block_reason':'no_recipient',
            'work':{'state':'waiting','operator':None,'employee_name':None,'revision':0,
                    'last_incoming':None,'no_reply_marked':False,'available_actions':[],
                    'source_revision':revision}}


def _observe(cur,key,w,dialog):
    if _should_reopen(w,dialog):
        return _change(cur,key,w,'reopen',None,None,None,None,dialog['last_incoming'])
    return w


def controls(current,w,dialog,online,can_update,now=None,*,direct_only=False):
    state=w.get('state','waiting')
    operator=w.get('operator_id')
    own=operator is not None and str(operator)==str(current['telegram_id'])
    inbound=dialog.get('last_incoming')
    marked=bool(inbound and w.get('marked_message')==inbound)
    actions=[]
    if state=='waiting' and online and inbound and (can_update or direct_only and operator is None):
        actions.append('accept')
    if can_update:
        if state=='closed' and online: actions.append('start')
        if state=='closed' and own: actions.append('transfer')
        if state=='accepted' and not own and current.get('role')=='owner': actions.append('takeover')
        if state=='accepted' and own:
            actions.extend(('close','transfer'))
            if inbound and not marked: actions.append('dismiss')
    reason=None
    if not can_update and not direct_only: reason='source_readonly'
    elif state=='closed': reason='closed'
    elif state=='waiting': reason='accept_required' if online else 'offline'
    elif not own: reason='other_operator'
    elif not dialog.get('peer') or direct_only and not inbound: reason='no_recipient'
    elif (dialog.get('incoming_at') or 0)<=((time.time() if now is None else now)-86400)*1_000_000:
        reason='outside_window'
    return {'work':{'state':state,'operator':str(operator) if operator is not None else None,
                    'employee_name':w.get('employee_name'),'revision':w.get('revision',0),
                    'last_incoming':inbound,'no_reply_marked':marked,'available_actions':actions,
                    # A list does not evaluate the agent's current pause state.
                    # This field only lets the UI discard a prior detail grant
                    # immediately when the current actor loses route authority.
                    'may_check_resume_ai':state in {'accepted','closed'} and own and allowed(current,'direct_text')},
            'can_reply':reason is None,'can_comment':can_update and own and state=='accepted',
            'send_block_reason':reason}


def _flags(cur,current):
    from tenant_dialog_presence import DEFAULT_STATUS, status_schema_ready, work_status_routing_requested
    tenant,actor=current['tenant_id'],current['telegram_id']
    source=source_for(tenant)
    can_update=allowed(current,'update')
    direct_only=not can_update and allowed(current,'direct_text')
    if direct_only and work_status_routing_requested(tenant,source):
        # The source grant has already been verified. The shared status policy's
        # Connect channel ACL cannot authorize an Instagram source.
        if not status_schema_ready(cur,require_offline=True):
            return False,False,True
        cur.execute("SELECT status FROM saas_dialog_employee_presence WHERE tenant_id=%s AND employee_id=%s",(tenant,actor))
        row=cur.fetchone()
        return (row['status'] if row else DEFAULT_STATUS)==DEFAULT_STATUS,False,True
    return (current.get('role')=='owner' or is_online(cur,tenant,actor,source_channel=source)),can_update,direct_only


def project_list(profile,page,limit,offset,company_age='all',include_age_proof=False):
    dialogs=page['dialogs']
    with _connect() as conn,conn.cursor() as cur:
        tenant,actor,current=principal(cur,profile)
        source=source_for(tenant)
        generation=page['generation']
        cur.execute(WORK+""" WHERE w.tenant_id=%s AND w.source_id=%s AND w.thread=ANY(%s::text[])""",
                    (tenant,source,[row['id'] for row in dialogs]))
        rows={(r['thread'],r['source_revision']):r for r in cur.fetchall()}
        online,can_update,direct_only=_flags(cur,current)
        visible=[]
        # Lock potentially reopened routes in a stable order across concurrent pages.
        for d in sorted(dialogs,key=lambda row:row['id']):
            if not d.get('peer'):
                if current.get('role')=='owner':
                    visible.append({**d,**_unidentified(current,generation),'needs_employee':False})
                continue
            key=route_key(current,d['id'],d['peer'],generation)
            w=rows.get(key[2:],{})
            if _should_reopen(w,d): w=_observe(cur,key,_read_locked(cur,key),d)
            if _visible(current,w):
                c=controls(current,w,d,online,can_update,direct_only=direct_only)
                c['work']['source_revision']=key[-1]
                visible.append({**d,**c,'unread':0 if w.get('state')=='closed' else d.get('unread',0),
                                'needs_employee':False})
        # Read only the exact peer generations already authorized in the list.
        # Ordinary employee pauses, manual mode and old handoffs are not badges.
        routes=[d for d in visible if d.get('peer') and d['work']['state']!='closed']
        if routes:
            cur.execute("""SELECT s.conversation_id,s.channel_id FROM saas_ai_conversation_state s
                JOIN unnest(%s::text[],%s::text[]) AS r(thread,source_revision)
                  ON (s.conversation_id,s.channel_id)=(r.thread,r.source_revision)
                WHERE s.tenant_id=%s AND s.provider='instagram' AND s.state='human'
                  AND s.reason IN ('trigger_reply_sent_then_handoff','customer_requested_manager',
                                   'customer_dissatisfied','instagram_automatic_send_unknown')
                  AND NOT EXISTS (SELECT 1 FROM saas_instagram_dialog_events e
                    WHERE e.tenant_id=s.tenant_id AND e.source_id=%s
                      AND (e.thread,e.source_revision)=(s.conversation_id,s.channel_id)
                      AND e.action IN ('accept','start','takeover','transfer')
                      AND e.created_at>=s.updated_at)""",
                ([d['id'] for d in routes],[d['work']['source_revision'] for d in routes],tenant,source))
            handoffs={(r['conversation_id'],r['channel_id']) for r in cur.fetchall()}
            for d in routes:
                d['needs_employee']=(d['id'],d['work']['source_revision']) in handoffs
        from tenant_instagram_company_priority import status_rows
        confirmed=[(d['id'],d['work']['source_revision']) for d in visible if d.get('peer')]
        typed=status_rows(cur,current,source,confirmed)
        matching=[]
        for d in visible:
            proof=typed.get((d['id'],d['work']['source_revision']),{})
            if company_age!='all' and proof.get('company_age')!=company_age:
                continue
            if proof.get('company_age')=='new':
                d['new_companies']=[{'id':'new-company-status','name':'','expires_on':proof['expires_on']}]
            if include_age_proof: d['company_age']=proof.get('company_age')
            matching.append(d)
        order={d['id']:i for i,d in enumerate(dialogs)}
        return {'dialogs':sorted(matching,key=lambda d:order[d['id']]),'account_username':page.get('account_username'),
                'comments_summary':page.get('comments_summary') if offset==0 else None,
                'next_offset':offset+limit if len(dialogs)==limit else None}


def _targets(cur,current,*,target=None):
    tenant,actor=current['tenant_id'],int(current['telegram_id'])
    if target is None:
        cur.execute("""SELECT telegram_id FROM saas_tenant_members WHERE tenant_id=%s AND active
                    AND telegram_id<>%s ORDER BY display_name,telegram_id""",(tenant,actor))
        ids=[row['telegram_id'] for row in cur.fetchall()]
    else:
        ids=[target] if target!=actor else []
    result=[]
    for member in ids:
        profile=read_access_profile(cur,tenant,member,lock=target is not None)
        if allowed(profile,'update') and (current.get('role')=='owner' or
                is_transfer_online(cur,tenant,member,source_channel=None,online_only=True,lock=target is not None)):
            result.append({'id':str(member),'name':profile.get('display_name') or str(member)})
    return result


def _timeline(cur,key):
    cur.execute("""SELECT e.id::text AS id,e.action,e.created_at,m.display_name AS employee_name,
        t.display_name AS target_name FROM saas_instagram_dialog_events e
        LEFT JOIN saas_tenant_members m ON m.tenant_id=e.tenant_id AND m.telegram_id=e.actor_id
        LEFT JOIN saas_tenant_members t ON t.tenant_id=e.tenant_id AND t.telegram_id=e.target_id
        WHERE e.tenant_id=%s AND e.source_id=%s AND e.thread=%s AND e.source_revision=%s
        ORDER BY e.revision DESC LIMIT %s""",(*key,PAGE_LIMIT))
    events=[{'id':str(r['id']),'action':r['action'],'employee_name':r['employee_name'],
             'target_name':r['target_name'],'at':r['created_at'].isoformat()} for r in reversed(cur.fetchall())]
    from tenant_dialog_internal_comments import _event
    cur.execute("""SELECT id,author_name,note,created_at FROM saas_dialog_internal_comments
        WHERE tenant_id=%s AND provider='instagram' AND channel_id=%s AND conversation_id=%s AND lead_id=0
        ORDER BY created_at DESC,id DESC LIMIT %s""",(key[0],key[3],key[2],PAGE_LIMIT))
    notes=[_event(r) for r in reversed(cur.fetchall())]
    from tenant_ai_dialog_activity import page as ai_activity_page
    activity=ai_activity_page(cur,key[0],'instagram',key[1],key[2],revision=key[3])
    return {'operator_events':events,'internal_comments':notes,**activity}


def required_action(mode,data=None):
    if mode in {'history','read','list','notice','attachment','receipt','queue_revision'}:
        return 'view'
    if mode=='send' and (data is None or 'template' not in data):
        return 'direct_text'
    if mode=='work' and (data is None or data.get('action') in {'accept','resume_ai'}):
        return 'direct_text'
    return 'update'


def _pause_for_employee(cur,key,reason):
    from tenant_instagram_automatic_queue import scope
    active=scope()
    if active and active[:2]==key[:2]:
        cur.execute("""WITH prior AS MATERIALIZED (
            SELECT state FROM saas_ai_conversation_state
            WHERE tenant_id=%s AND provider='instagram' AND channel_id=%s AND conversation_id=%s FOR UPDATE),
          changed AS (
            INSERT INTO saas_ai_conversation_state AS s
              (tenant_id,provider,channel_id,conversation_id,state,reason)
            VALUES(%s,'instagram',%s,%s,'human',%s)
            ON CONFLICT(tenant_id,provider,channel_id,conversation_id) DO UPDATE SET
            state='human',reason=excluded.reason,revision=s.revision+1,updated_at=now()
            WHERE s.state='active' OR s.reason IN ('operator_agent_assigned','instagram_staff_accepted')
            RETURNING state)
          SELECT 1 FROM prior,changed WHERE prior.state='active'""",
          (key[0],key[3],key[2],key[0],key[3],key[2],reason))
        if cur.fetchone():
            from tenant_ai_dialog_activity import record
            record(cur,key[0],'instagram',key[1],key[2],'ai_agent_paused',revision=key[3])


def _automatic_resume_target(cur,key,current,w):
    from tenant_instagram_automatic_queue import scope
    active=scope()
    if (not active or active[:2]!=key[:2] or w.get('state') not in {'accepted','closed'}
        or str(w.get('operator_id'))!=str(current['telegram_id'])
        or not allowed(current,'direct_text')):
        return None
    cur.execute("""SELECT agent_id::text,state,reason FROM saas_ai_conversation_state
      WHERE tenant_id=%s AND provider='instagram' AND channel_id=%s AND conversation_id=%s FOR UPDATE""",
      (key[0],key[3],key[2]))
    prior=cur.fetchone()
    if prior and (prior['state'] not in {'human','paused'} or prior['reason']=='operator_agent_assigned'):
        return None
    agent_id=(prior or {}).get('agent_id')
    cur.execute("""SELECT id::text FROM saas_ai_agents WHERE tenant_id=%s AND archived_at IS NULL
      AND enabled AND role='primary' AND mode='automatic' AND scopes @> %s::jsonb
      AND (%s::uuid IS NULL OR id=%s::uuid) ORDER BY id FOR SHARE""",
      (key[0],json.dumps([{'provider':'instagram','channel_id':key[1]}]),agent_id,agent_id))
    candidates=cur.fetchall()
    return candidates[0]['id'] if len(candidates)==1 else None


def operate(profile,mode,page,expected_source,data,forward=None,*,native_guard=None,observe=True):
    """A final send holds the same source/member and route locks as transfer and close."""
    dialog=page['dialog']
    with _connect() as conn,conn.cursor() as cur:
        if native_guard is not None:
            native_guard(cur)
        tenant,actor,current=principal(cur,profile,required_action(mode,data))
        if not dialog.get('peer') and mode=='history':
            controls_only=_unidentified(current,dialog.get('generation'))
            if expected_source!=controls_only['work']['source_revision']:
                raise TenantLinearError('external_route_changed',409)
            return {**page,**controls_only,'account_username':dialog.get('account_username'),
                    'operator_events':[],'internal_comments':[]}
        key=route_key(current,dialog['id'],dialog.get('peer'),dialog.get('generation'))
        if expected_source!=key[-1]:
            raise TenantLinearError('external_route_changed',409)
        w=_read_locked(cur,key)
        if observe or mode not in {'attachment','receipt'}:
            w=_observe(cur,key,w,dialog)
        if mode=='work':
            digest=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
                        ('instagram-request:'+tenant+':'+data['request'],))
            cur.execute("""SELECT actor_id,input_hash,revision FROM saas_instagram_dialog_events
                WHERE tenant_id=%s AND id=%s""",(tenant,data['request']))
            replay=cur.fetchone()
            if replay:
                if replay['actor_id']!=actor or replay['input_hash']!=digest:
                    raise TenantLinearError('request_id_conflict',409)
                return {'state':'applied','revision':replay['revision']}
        if not _visible(current,w):
            raise TenantLinearError('dialog_unavailable',404)
        online,can_update,direct_only=_flags(cur,current)
        c=controls(current,w,dialog,online,can_update,direct_only=direct_only)
        work=c['work']
        work['source_revision']=key[-1]
        resume=None
        if mode=='history' or (mode=='work' and data['action']=='resume_ai'):
            resume=_automatic_resume_target(cur,key,current,w)
            if resume:
                work['available_actions'].append('resume_ai')
        if mode=='history':
            capabilities=dialog.get('capabilities') or []
            from tenant_instagram_company_priority import badges
            priority=badges(cur,current,key[1],[(key[2],key[3])])
            return {**page,**c,**_timeline(cur,key),'account_username':dialog.get('account_username'),
                    'new_companies':priority.get((key[2],key[3]),[]),
                    'can_send_templates':can_update and c['can_reply'] and 'templates' in capabilities,
                    'can_message_action':can_update and c['can_reply'] and 'actions' in capabilities,
                    'can_send_media':can_update and c['can_reply'] and 'media' in capabilities}
        if mode=='targets':
            if 'transfer' not in work['available_actions']: raise TenantLinearError('transfer_forbidden',403)
            return {'targets':_targets(cur,current)}
        proof={'generation':dialog['generation'],'peer':dialog['peer']}
        if mode in {'attachment','receipt'}:
            return forward(proof)
        if mode=='read':
            return forward({'thread':key[2],'read_through':data['read_through'],
                            'proof':{'generation':dialog['generation'],'peer':dialog['peer']}})
        if data['revision']!=work['revision']:
            raise TenantLinearError('dialog_changed',409)
        if mode=='comment':
            if not c['can_comment']: raise TenantLinearError('comment_forbidden',403)
            note=data['note'].strip()
            if not note or len(note)>MAX_LENGTH or '\x00' in note or any(0xD800<=ord(ch)<=0xDFFF for ch in note):
                raise TenantLinearError('invalid_comment',400)
            return {'comment':save_authorized(cur,(tenant,'instagram',key[-1],key[2],0),data['request'],
                        actor,str(current.get('display_name') or '')[:120],note)}
        if mode in {'send','upload','message_action'}:
            if not c['can_reply']: raise TenantLinearError(c['send_block_reason'],409)
            if mode in {'upload','message_action'}:
                result=forward(proof)
                if mode=='upload' and result.get('state') in ('accepted','unknown'):
                    _pause_for_employee(cur,key,'instagram_staff_replied')
                return result
            payload={'request':data['request'],'thread':key[2],'text':data['text'],'proof':proof}
            if 'reply_to' in data:
                payload['reply_to']=data['reply_to']
            if 'template' in data:
                payload['template']=data['template']
            result=forward(payload)
            if result.get('state') in ('accepted','unknown'):
                _pause_for_employee(cur,key,'instagram_staff_replied')
            return result
        action=data['action']
        if action not in work['available_actions']: raise TenantLinearError('action_unavailable',409)
        operator=actor
        if action=='resume_ai':
            cur.execute("""INSERT INTO saas_ai_conversation_state AS s
                (tenant_id,provider,channel_id,conversation_id,agent_id,state,resumed_at)
                VALUES(%s,'instagram',%s,%s,%s,'active',clock_timestamp())
                ON CONFLICT (tenant_id,provider,channel_id,conversation_id) DO UPDATE SET
                agent_id=excluded.agent_id,state='active',reason='',
                resumed_at=excluded.resumed_at,updated_at=clock_timestamp(),revision=s.revision+1""",
                (key[0],key[3],key[2],resume))
            from tenant_ai_dialog_activity import record
            record(cur,key[0],'instagram',key[1],key[2],'ai_agent_resumed',revision=key[3],actor=actor)
            operator=w['operator_id']
        if action=='transfer':
            operator=int(data['target'])
            if not _targets(cur,current,target=operator): raise TenantLinearError('transfer_forbidden',403)
        if action=='dismiss' and data['message']!=dialog.get('last_incoming'):
            raise TenantLinearError('dialog_changed',409)
        updated=_change(cur,key,w,action,actor,operator,data['request'],digest,dialog.get('last_incoming'))
        if action in {'accept','start','takeover'}:
            _pause_for_employee(cur,key,'instagram_staff_accepted')
        # Final operation: serialize source-level revisions only after all
        # per-dialog and request locks. No later code may acquire route locks.
        from uuid import uuid4
        cur.execute("""INSERT INTO saas_instagram_queue_revision(tenant_id,source_id,revision)
            VALUES(%s,%s,%s) ON CONFLICT(tenant_id,source_id)
            DO UPDATE SET revision=excluded.revision""",(tenant,key[1],str(uuid4())))
        return {'state':'applied','revision':updated['revision']}
