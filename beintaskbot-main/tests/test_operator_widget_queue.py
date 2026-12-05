"""Real SQL integration of the inbox lifecycle with a synthetic Operator route."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

import tenant_beinsystems_operator as op
import tenant_dialog_internal_comments as comments
import tenant_dialog_lifecycle as lifecycle
import tenant_operator_widget as widget
import tenant_operator_widget_queue as queue
import tenant_operator_widget_sync as sync
from tenant_linear_policy import TenantLinearError
from test_operator_widget import CHAT, CREDENTIALS, PROFILE
from test_tenant_support_inbox import A, B, db, database


def test_queue_lifecycle_replay_filter_and_delivery_boundary(db, monkeypatch):
    monkeypatch.setenv("BEINSYSTEMS_OPERATOR_TENANT_ID", A)
    monkeypatch.setenv("BEINSYSTEMS_WIDGET_QUEUE_ENABLED", "true")
    monkeypatch.setattr(op, "_connect", lambda: db)
    monkeypatch.setattr(op, "_credentials", lambda tenant: CREDENTIALS)
    import tenant_operator_widget_transport as transport

    monkeypatch.setattr(transport, "socket_block_reason", lambda _: "widget_socket_unavailable")
    cur = db.cursor()
    lifecycle.migrate(cur)
    comments.provision_schema(cur)
    cur.execute(
        """INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
        VALUES(%s,'active',now(),true,1)""",
        (A,),
    )
    cur.execute(
        """INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
        VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
        (A, json.dumps({k: v for k, v in CREDENTIALS.items() if k != "token"})),
    )
    routes = widget._routes([CHAT], CREDENTIALS)
    sync.snapshot(cur, A, CREDENTIALS, routes, "integration")
    key = (A, CREDENTIALS["connection_instance_id"], 15, widget._hash([CHAT["client_id"]]))
    params = dict(provider=sync.PROVIDER, channel_id=key[1], lead_id=key[2], conversation_id=key[3])

    def send(mid, at):
        cur.execute("SELECT * FROM saas_widget_dialogs WHERE " + sync.KEY, key)
        sync.ingest(
            cur,
            cur.fetchone(),
            [
                {
                    "id": str(mid),
                    "name": "",
                    "sender": "client",
                    "text": "test",
                    "created_at": at.isoformat(),
                    "attachment": False,
                }
            ],
            False,
        )
        db.commit()

    start = datetime.now(timezone.utc)
    send(1, start - timedelta(days=2))

    def page():
        return queue.history(PROFILE, params)

    def change(action, route=None, **extra):
        return queue.mutate(
            PROFILE,
            {
                **params,
                "action": action,
                "request_id": str(uuid.uuid4()),
                "expected_revision": (route or page()["dialog"])["lifecycle"]["revision"],
                **extra,
            },
        )

    with pytest.raises(TenantLinearError):
        page()
    send(2, start + timedelta(seconds=1))
    send(2, start + timedelta(seconds=1))
    page1 = page()
    assert len(page1["messages"]) == 1
    assert page1["dialog"]["widget_history_scope"] == "full"
    assert page1["dialog"]["lifecycle"]["state"] == "waiting"
    assert page1["dialog"]["can_add_internal_comment"]
    assert page1["dialog"]["company_status"] == "unlinked"
    with monkeypatch.context() as assigned_only:
        assigned_only.setattr(queue, "widget_allowed", lambda profile, action="view", *, assigned=False, provider_action=True: assigned)
        preview = page()
        assert preview["dialog"]["widget_history_scope"] == "admission_preview"
        assert [message["id"] for message in preview["messages"]] == ["2"]
        assert preview["operator_events"] == []
        assert not preview["dialog"]["can_send"]
        assert preview["read_through_message_id"] is None
    _, _, policy = queue.access(cur, PROFILE)
    rows, channel = queue.cards(cur, policy, "active", queue.guard(cur, A))
    assert [(c["lead_id"], c["unread_count"]) for c in rows] == [(15, 1)]
    assert channel == {"id": "operator_widget:" + key[1], "name": "Чат сайта BeinSystems"}
    # Exercise the normal listing and its channel filter, including pagination and counters.
    import tenant_operator_dialogs as inbox

    monkeypatch.setattr(inbox, "_connect", lambda: db)
    regular = inbox.listing(PROFILE, channel=channel["id"])
    assert channel in regular["channels"]
    assert [(r["provider"], r["lead_id"]) for r in regular["dialogs"]] == [(sync.PROVIDER, 15)]
    account = CHAT["account"]
    assert regular["dialogs"][0]["dialog_company_name"] == account
    assert [r["lead_id"] for r in inbox.listing(PROFILE, search=account)["dialogs"]] == [15]
    company = str(uuid.uuid4())
    cur.execute("INSERT INTO saas_crm_native_companies(id,tenant_id,name,email) VALUES(%s,%s,'Confirmed Co','synthetic@example.invalid')", (company, A))
    cur.execute("""INSERT INTO saas_beinsystems_operator_links
        (id,tenant_id,connection_generation,connection_instance_id,local_entity_type,local_entity_id,
         external_entity_type,external_id,verification_basis,evidence_summary,verified_by)
        VALUES(%s,%s,%s,%s,'company',%s,'account',%s,'manual','Verified in test',11)""",
        (str(uuid.uuid4()), A, CREDENTIALS["generation"], key[1], company, account))
    db.commit()
    linked = page()["dialog"]
    assert (linked["dialog_company_name"], linked["crm_company_id"], linked["operator_account"]) == (
        "Confirmed Co", company, account)
    assert linked["company_status"] == "linked"
    assert linked["company_details"]["email"] == "synthetic@example.invalid"
    assert [r["lead_id"] for r in inbox.listing(PROFILE, search="Confirmed Co")["dialogs"]] == [15]
    # Same route without new activity: replace or remove only the source assertion.
    for changed, expected in [("other-account", "other-account"), (None, None), (["invalid"], None), (account, "Confirmed Co")]:
        sync.snapshot(cur, A, CREDENTIALS, widget._routes([{**CHAT, "account": changed}], CREDENTIALS), "integration")
        db.commit()
        assert page()["dialog"]["dialog_company_name"] == expected
        assert page()["dialog"]["lifecycle"]["state"] == "waiting"
    with pytest.raises(TenantLinearError):
        queue.history({"tenant_id": B, "telegram_id": 22}, params)
    import tenant_platform

    monkeypatch.setattr(tenant_platform, "_connect", lambda: db)
    note = {**params, "request_id": str(uuid.uuid4()), "note": "internal only"}
    assert comments.save(PROFILE, note) == comments.save(PROFILE, note)
    assert queue.cards(cur, policy, "active", queue.guard(cur, A))[0][0]["unread_count"] == 1
    monkeypatch.setattr(widget, "_post", lambda *_: [CHAT])
    with monkeypatch.context() as closed_in_operator:
        closed_in_operator.setattr(widget, "_post", lambda *_: [{**CHAT, "status":"closed"}])
        with pytest.raises(TenantLinearError, match="Сессия закрыта"):
            change("accept")
    change("accept")
    assert page()["dialog"]["send_block_reason"] == "widget_reply_identity_missing"
    assert [c["note"] for c in page()["internal_comments"]] == ["internal only"]
    assert not any(m["body"] == "internal only" for m in page()["messages"])
    cur.execute(
        """INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name,permissions)
        VALUES(%s,33,'operator','Agent','["dialogs","operator_data","operator_api"]'::jsonb)""",
        (A,),
    )
    db.commit()
    transfer = {
        **params,
        "action": "transfer",
        "request_id": str(uuid.uuid4()),
        "target_employee_id": 33,
        "expected_revision": page()["dialog"]["lifecycle"]["revision"],
    }
    assert queue.transfer_candidates(PROFILE, transfer) == {
        "targets": [{"employee_id": 33, "name": "Agent"}], "allow_offline": True,
    }
    admin_transfer = {**transfer, "allow_offline": True}
    receipt = lifecycle.mutate(PROFILE, admin_transfer)
    assert receipt["lifecycle"]["operator_id"] == 33
    assert lifecycle.mutate(PROFILE, admin_transfer) == receipt
    # The retained #960 reader also respects a newly accepted employee's ownership.
    monkeypatch.setattr(
        widget, "_post", lambda path, body, creds: [CHAT] if path.endswith("getActiveChats") else []
    )
    assert widget.handle(PROFILE, {"action": "list"})["chats"] == []
    with pytest.raises(op.OperatorError):
        widget.handle(PROFILE, {"action": "history", "chat_id": "15", "revision": routes[15][1]})
    with pytest.raises(TenantLinearError):
        page()
    recipient = {"tenant_id": A, "telegram_id": 33}
    owned = queue.history(recipient, params)
    assert owned["internal_comments"][0]["note"] == "internal only"
    assert owned["dialog"]["crm_company_id"] is None
    assert owned["dialog"]["company_status"] == "denied"
    assert "company_details" not in owned["dialog"]
    assert owned["dialog"]["dialog_company_name"] == account
    # The provider sender is distinct from both the CRM owner and the operator.
    from cryptography.fernet import Fernet
    from tenant_operator_widget_sender import _binding
    link_id = str(uuid.uuid4())
    cur.execute("INSERT INTO saas_tenant_members(tenant_id,telegram_id,role,display_name) VALUES(%s,44,'operator','Shared sender')",(A,))
    link = {"id":link_id, "member_telegram_id":44, "connection_instance_id":key[1],
            "connection_generation":CREDENTIALS["generation"], "operator_login":"staff", "operator_account":"team"}
    cipher = Fernet(Fernet.generate_key())
    blob = cipher.encrypt(json.dumps({"binding":_binding(A,link),"token":"personal"}).encode())
    cur.execute("""INSERT INTO saas_beinsystems_operator_employee_links
        (id,tenant_id,connection_instance_id,connection_generation,member_telegram_id,operator_login,
         operator_account,verification_basis,evidence_summary,verified_by,widget_reply_ciphertext)
        VALUES(%s,%s,%s,%s,44,'staff','team','manual','test fixture',11,decode(%s,'hex'))""",
        (link_id,A,key[1],CREDENTIALS["generation"],blob.hex()))
    assigned = {**CHAT, "operator":"staff@team"}
    sync.snapshot(cur,A,CREDENTIALS,widget._routes([assigned],CREDENTIALS),"integration")
    db.commit()
    with monkeypatch.context() as patch:
        from tenant_policy import TenantPolicy
        prior_scope = TenantPolicy.action_scope
        def scope_for_actor(policy, module, action):
            if int(policy.profile.get("telegram_id",0)) == 33 and module == "dialogs":
                return "self"
            return prior_scope(policy,module,action)
        patch.setattr(TenantPolicy,"action_scope",scope_for_actor)
        patch.setattr(op,"_fernet",lambda: cipher)
        def upstream(path, body, credentials):
            assert credentials["token"] == CREDENTIALS["token"]
            return [assigned] if path.endswith("getActiveChats") else []
        patch.setattr(widget,"_post",upstream)
        sent = []
        def dispatch(credentials, row, text, request_id):
            sent.append((credentials["widget_login"],credentials["token"],row["client_id"]))
            return {"state":"unknown"}
        patch.setattr(transport,"send_reply",dispatch)
        patch.setattr(transport,"socket_block_reason",lambda c: "" if c["token"]=="personal" else "widget_socket_auth_denied")
        cur.execute("UPDATE saas_widget_dialogs SET state='waiting',operator_id=NULL WHERE " + sync.KEY,key)
        db.commit()
        preview = queue.history(recipient,params)
        assert preview["internal_comments"] == preview["operator_events"] == []
        assert [m["id"] for m in preview["messages"]] == ["2"]
        assert preview["dialog"]["lifecycle"]["can_accept"] and not preview["dialog"]["can_send"]
        _, _, restricted = queue.access(cur,recipient)
        assert queue.cards(cur,restricted,"active",queue.guard(cur,A))[0][0]["lifecycle"]["can_accept"]
        accept = {**params,"action":"accept","request_id":str(uuid.uuid4()),
                  "expected_revision":preview["dialog"]["lifecycle"]["revision"]}
        with patch.context() as offline:
            offline.setattr(queue,"is_online",lambda *args,**kwargs:False)
            assert not queue.history(recipient,params)["dialog"]["lifecycle"]["can_accept"]
            with pytest.raises(TenantLinearError):
                lifecycle.mutate(recipient,accept)
        with patch.context() as denied:
            denied.setattr(TenantPolicy,"action_scope",lambda self,module,action:
                "none" if module=="dialogs" and action=="update" else scope_for_actor(self,module,action))
            assert queue.cards(cur,restricted,"active",queue.guard(cur,A))[0] == []
            with pytest.raises(TenantLinearError):
                queue.history(recipient,params)
            with pytest.raises(TenantLinearError):
                comments.save(recipient,{**note,"request_id":str(uuid.uuid4())})
        receipt = lifecycle.mutate(recipient,accept)
        assert receipt["lifecycle"]["operator_id"] == 33
        assert lifecycle.mutate(recipient,accept) == receipt
        with pytest.raises(TenantLinearError):
            lifecycle.mutate(PROFILE,{**accept,"request_id":str(uuid.uuid4())})
        with pytest.raises(TenantLinearError):
            page()
        assert queue.history(recipient,params)["dialog"]["can_send"]
        close_cmd = {**accept, "action":"close", "request_id":str(uuid.uuid4()),
            "expected_revision":queue.history(recipient,params)["dialog"]["lifecycle"]["revision"]}
        lifecycle.mutate(recipient, close_cmd)
        closed = queue.history(recipient,params)
        assert closed["dialog"]["lifecycle"]["can_start"] and not closed["dialog"]["can_send"]
        assert closed["dialog"]["can_add_internal_comment"]
        assert queue.cards(cur,restricted,"completed",queue.guard(cur,A))[0][0]["lead_id"] == 15
        with patch.context() as view_only:
            view_only.setattr(TenantPolicy,"action_scope",lambda self,module,action:
                "none" if module=="dialogs" and action=="update" else scope_for_actor(self,module,action))
            assert not queue.history(recipient,params)["dialog"]["can_add_internal_comment"]
            with pytest.raises(TenantLinearError):
                comments.save(recipient,{**note,"request_id":str(uuid.uuid4())})
        start_cmd = {**close_cmd, "action":"start", "request_id":str(uuid.uuid4()),
            "expected_revision":closed["dialog"]["lifecycle"]["revision"]}
        with patch.context() as upstream_closed:
            upstream_closed.setattr(widget,"_post",lambda *_:[{**assigned, "status":"closed"}])
            with pytest.raises(TenantLinearError):
                lifecycle.mutate(recipient,start_cmd)
        restart = lifecycle.mutate(recipient,start_cmd)
        assert lifecycle.mutate(recipient,start_cmd) == restart
        assert restart["operator_event"]["kind"] == "start"
        assert not sent
        staff = {**PROFILE, **recipient,"role":"operator","permissions":["dialogs","operator_data","operator_api"]}
        command = {"action":"reply","chat_id":"15","revision":routes[15][1],
                   "request_id":str(uuid.uuid4()),"text":"synthetic reply"}
        with pytest.raises(op.OperatorError):
            widget.handle(PROFILE,{**command,"request_id":str(uuid.uuid4())})
        assert widget.handle(staff,command)["state"] == "unknown"
        assert widget.handle(staff,command)["state"] == "unknown"
        assert sent == [("staff@team","personal",CHAT["client_id"])]
        cur.execute("SELECT actor,crm_author_name FROM saas_operator_widget_replies WHERE tenant_id=%s AND request_id=%s",
                    (A,command["request_id"]))
        assert cur.fetchone() == {"actor":33,"crm_author_name":"Agent"}
        # Transfer the conversation to the owner, who sends with the same
        # upstream identity. The durable receipt and history identify the owner.
        lifecycle.mutate(recipient,{**transfer,"target_employee_id":11,"request_id":str(uuid.uuid4()),
            "expected_revision":queue.history(recipient,params)["dialog"]["lifecycle"]["revision"]})
        with pytest.raises(op.OperatorError):
            widget.handle(staff,{**command,"text":"no longer mine","request_id":str(uuid.uuid4())})
        with pytest.raises(TenantLinearError):
            queue.history(recipient,params)
        _, _, restricted = queue.access(cur,recipient)
        assert queue.cards(cur,restricted,"active",queue.guard(cur,A))[0] == []
        def confirmed(credentials, row, text, request_id):
            assert credentials["widget_login"] == "staff@team" and credentials["token"] == "personal"
            return {"state":"saved","message_id":"71"}
        patch.setattr(transport,"send_reply",confirmed)
        message = {**command,"text":"owner reply","request_id":str(uuid.uuid4())}
        assert widget.handle(PROFILE,message) == {"state":"saved","message_id":"71"}
        cur.execute("""INSERT INTO saas_widget_messages
            (tenant_id,instance,chat_id,identity,mid,sender,author,body,attachment,at,fresh)
            VALUES(%s,%s,%s,%s,71,'operator','staff@team','owner reply',false,now(),true)""",key)
        db.commit()
        history = queue.history(PROFILE,params)["messages"]
        assert [(m["author_name"],m["author_type"]) for m in history if m["id"]=="71"] == [("Owner","employee")]
        cur.execute("DELETE FROM saas_widget_messages WHERE tenant_id=%s AND mid=71",(A,))
        db.commit()
        lifecycle.mutate(PROFILE,{**transfer,"request_id":str(uuid.uuid4()),
            "expected_revision":page()["dialog"]["lifecycle"]["revision"]})
        owned = queue.history(recipient,params)
        cur.execute("UPDATE saas_beinsystems_operator_employee_links SET revoked_at=now() WHERE id=%s",(link_id,))
        db.commit()
        assert not queue.history(recipient,params)["dialog"]["can_send"]
    sync.snapshot(cur,A,CREDENTIALS,routes,"integration")
    db.commit()
    cur.execute("UPDATE saas_beinsystems_operator_links SET revoked_at=now() WHERE tenant_id=%s AND local_entity_id=%s", (A, company))
    db.commit()
    lifecycle.mutate(
        recipient,
        {
            **transfer,
            "target_employee_id": 11,
            "request_id": str(uuid.uuid4()),
            "expected_revision": owned["dialog"]["lifecycle"]["revision"],
        },
    )
    queue.read(PROFILE, {**params, "message_id": "2"})
    assert queue.cards(cur, policy, "active", queue.guard(cur, A))[0][0]["unread_count"] == 0
    change("dismiss", individual_no_reply=True, message_id="2")
    assert page()["dialog"]["lifecycle"]["state"] == "accepted"
    assert page()["dialog"]["lifecycle"]["no_reply_needed"]
    # Operator can revoke its reply route after the CRM operator accepts.
    # The accepted owner can finish locally, without permission to send or transfer.
    foreign = {**CHAT, "operator": "foreign@team"}
    sync.snapshot(cur, A, CREDENTIALS, widget._routes([foreign], CREDENTIALS), "integration")
    db.commit()
    dialog = page()["dialog"]
    assert dialog["lifecycle"]["can_close"]
    assert not dialog["can_send"] and not dialog["lifecycle"]["can_transfer"]
    assert dialog["can_add_internal_comment"] and not dialog["lifecycle"]["can_dismiss"]
    assert dialog["send_block_reason"] == "widget_assigned_elsewhere"
    assert queue.cards(cur, policy, "active", queue.guard(cur, A))[0][0]["lifecycle"]["can_close"]
    with pytest.raises(TenantLinearError):
        lifecycle.mutate(recipient, {**params, "action": "close", "request_id": str(uuid.uuid4()),
                                     "expected_revision": dialog["lifecycle"]["revision"]})
    with pytest.raises(TenantLinearError):
        change("transfer", target_employee_id=33)
    change("close")
    closed_upstream = {**foreign, "status":"closed"}
    sync.snapshot(cur,A,CREDENTIALS,widget._routes([closed_upstream],CREDENTIALS),"integration")
    db.commit()
    closed = page()["dialog"]
    assert closed["lifecycle"]["action_block_reason"] == "widget_session_closed"
    assert not closed["lifecycle"]["can_start"]
    closed_note = {**note,"request_id":str(uuid.uuid4()),"note":"after close"}
    comments.save(PROFILE,closed_note)
    assert [n["note"] for n in page()["internal_comments"]] == ["internal only", "after close"]
    # An absent provider row still has the local closed history and its notes.
    sync.snapshot(cur,A,CREDENTIALS,{},"integration")
    db.commit()
    assert page()["dialog"]["lifecycle"]["action_block_reason"] == "widget_session_unavailable"
    sync.snapshot(cur,A,CREDENTIALS,routes,"integration")
    db.commit()
    send(2, start + timedelta(seconds=1))
    assert page()["dialog"]["lifecycle"]["state"] == "closed"
    send(3, start + timedelta(seconds=5))
    assert page()["dialog"]["lifecycle"]["state"] == "waiting"
    assert [m["id"] for m in page()["messages"]] == ["2", "3"]
    assert len(queue.cards(cur, policy, "active", queue.guard(cur, A))[0]) == 1
    with pytest.raises(TenantLinearError):
        queue.history(PROFILE, {**params, "conversation_id": "other"})

    import tenant_operator_dialog_removal as removal
    monkeypatch.setattr(removal, "_connect", lambda: db)
    assert page()["dialog"]["can_remove_dialog"]
    remove = {**params, "confirmed": True, "request_id": str(uuid.uuid4())}
    assert removal.remove(PROFILE, remove)["removed"]
    assert queue.cards(cur, policy, "all", queue.guard(cur, A))[0] == []
    assert [m["id"] for m in page()["messages"]] == ["2", "3"]
    send(4, start + timedelta(seconds=6))
    assert len(queue.cards(cur, policy, "all", queue.guard(cur, A))[0]) == 1
    removal.remove(PROFILE, remove)
    assert len(queue.cards(cur, policy, "all", queue.guard(cur, A))[0]) == 1


def test_worker_skips_dormant_history_and_resumes_new_pages(db, monkeypatch):
    monkeypatch.setattr(op, "_connect", lambda: db)
    monkeypatch.setattr(op, "_credentials", lambda tenant: CREDENTIALS)
    cur = db.cursor()
    cur.execute(
        """INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
        VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
        (A, json.dumps({k: v for k, v in CREDENTIALS.items() if k != "token"})),
    )
    db.commit()
    ids = list(range(1, 77))
    start = datetime.now(timezone.utc)

    updated = start - timedelta(days=1)
    calls = []

    def upstream(path, data, credentials):
        if path == "/chat/getActiveChats":
            return [{**CHAT, "updated_at": updated.isoformat()}]
        calls.append(data.copy())
        assert path == "/chat/getMessages" and data["chat_id"] == 15
        chosen = [mid for mid in ids if mid < data.get("before_id", 10**6)][-sync.PAGE :]
        return [
            {
                "id": mid,
                "chat_id": 15,
                "client_id": CHAT["client_id"],
                "sender_type": "client",
                "text": "test",
                "created_at": (start + timedelta(days=1 if mid >= 77 else -1)).isoformat(),
            }
            for mid in chosen
        ]

    monkeypatch.setattr(sync, "_post", upstream)
    sync.sync_once(A)
    assert calls == []
    cur.execute("SELECT count(*) AS n FROM saas_widget_dialogs WHERE tenant_id=%s", (A,))
    assert cur.fetchone()["n"] == 0
    updated = start + timedelta(days=1)
    ids.extend(range(77, 77 + sync.PAGE + 2))  # Multiple new pages after activation.
    sync.sync_once(A)
    ids.append(ids[-1] + 1)  # A new arrival during pagination is picked up after restart.
    for _ in range(4):
        sync.sync_once(A)
    cur.execute(
        "SELECT count(*) AS total,count(*) FILTER(WHERE fresh) AS unread FROM saas_widget_messages WHERE tenant_id=%s",
        (A,),
    )
    assert cur.fetchone() == {"total": sync.PAGE + 3, "unread": sync.PAGE + 3}
    assert not any(req.get("before_id", 77) < 77 for req in calls)
    cur.execute("SELECT state,latest_in,high_id FROM saas_widget_dialogs WHERE tenant_id=%s", (A,))
    assert cur.fetchone() == {"state": "waiting", "latest_in": ids[-1], "high_id": ids[-1]}


def test_sync_failure_diagnostics_do_not_include_sensitive_exception_text(db, monkeypatch):
    monkeypatch.setattr(op, "_connect", lambda: db)
    monkeypatch.setattr(op, "_credentials", lambda tenant: CREDENTIALS)
    stages = []

    def denied(*_):
        raise op.OperatorError("secret response body", upstream_http_status=403)

    monkeypatch.setattr(sync, "_post", denied)
    with pytest.raises(op.OperatorError) as error:
        sync.sync_once(A, stage=stages.append)
    assert stages == ["credentials", "database_lock", "active_chats"]
    assert sync._safe_failure(error.value) == "operator_http_403"
    invalid = op.OperatorError("secret response body", 502)
    assert sync._safe_failure(invalid) == "operator_invalid_response"
    other = RuntimeError("customer text must never enter logs")
    assert sync._safe_failure(other) == "internal_error"


def test_owner_alert_only_once_per_current_401_and_rearms_after_success(monkeypatch):
    from contextlib import contextmanager
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    import asyncio
    import tenant_operator_auth_notice as alerts
    import tenant_connect_health
    import tenant_operator_widget_sync

    row = {'status': 'connected', 'secrets': b'credential-one', 'metadata': {}}

    @contextmanager
    def connection():
        yield SimpleNamespace(cursor=cursor)

    @contextmanager
    def cursor():
        yield object()

    def save(_cur, _tenant, state):
        if state is None:
            row['metadata'].pop(alerts.KEY, None)
        else:
            row['metadata'][alerts.KEY] = state

    monkeypatch.setattr(alerts, '_alert_db', connection)
    monkeypatch.setattr(alerts, '_operator_row', lambda *a, **kw: row)
    monkeypatch.setattr(alerts, '_link_connection_scope', lambda row: ('generation', 'instance'))
    monkeypatch.setattr(alerts, '_fernet', lambda: SimpleNamespace(
        decrypt=lambda data: b'{"token":"current"}' if data == b'credential-one' else b'{"token":"new"}'))
    monkeypatch.setattr(alerts, '_save', save)
    monkeypatch.setattr(tenant_operator_widget_sync, 'enabled', lambda: 'tenant')
    monkeypatch.setattr(tenant_connect_health, '_owner', lambda *args: 17)
    credentials = {'generation': 'generation', 'connection_instance_id': 'instance', 'token': 'current'}

    alerts.observe('tenant', {**credentials, 'token': 'obsolete'}, blocked=True)
    assert alerts._state(row) == {}
    alerts.observe('tenant', credentials, blocked=True)
    first = alerts._state(row)['id']
    alerts.observe('tenant', credentials, blocked=True)
    assert alerts._state(row)['id'] == first

    bot = SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=1)))
    logger = SimpleNamespace(warning=lambda *_: None)
    asyncio.run(alerts.deliver(bot, logger))
    asyncio.run(alerts.deliver(bot, logger))
    bot.send_message.assert_awaited_once()
    assert bot.send_message.call_args.kwargs['chat_id'] == 17
    assert '401' in bot.send_message.call_args.kwargs['text']
    assert 'current' not in bot.send_message.call_args.kwargs['text']

    alerts.observe('tenant', credentials, blocked=False)
    assert alerts._state(row)['status'] == 'recovered_pending'
    asyncio.run(alerts.deliver(bot, logger))
    assert bot.send_message.await_count == 2
    assert 'снова принимает' in bot.send_message.call_args.kwargs['text']
    assert alerts._state(row) == {}
    alerts.observe('tenant', credentials, blocked=True)
    assert alerts._state(row)['id'] != first
    row['secrets'] = b'renewed'
    asyncio.run(alerts.deliver(bot, logger))
    assert bot.send_message.await_count == 2


@pytest.mark.parametrize('case',['valid','old_accept','late_message','partial','generation','no_binding','transfer','unproved_staff','http'])
def test_widget_training_needs_typed_acceptance_and_complete_current_window(db,monkeypatch,case):
    from tenant_widget_training_window import _scope_revision,pin_click,read_window
    from tenant_widget_agent_assignment import manage
    from test_tenant_support_inbox import AGENT,seed_job
    monkeypatch.setenv('BEINSYSTEMS_OPERATOR_TENANT_ID',A)
    monkeypatch.setenv('BEINSYSTEMS_WIDGET_QUEUE_ENABLED','true')
    monkeypatch.setattr(op,'_connect',lambda:db)
    monkeypatch.setattr(op,'_credentials',lambda tenant:CREDENTIALS)
    monkeypatch.setattr(queue,'_reply_block',lambda *a,**kw:None)
    instance,generation=CREDENTIALS['connection_instance_id'],CREDENTIALS['generation']
    identity=widget._hash([CHAT['client_id']])
    key=(A,instance,15,identity)
    route={'provider':'operator_widget','channel_id':instance,'conversation_id':identity,'lead_id':15}
    seed_job(db)
    with db.cursor() as cur:
        lifecycle.migrate(cur)
        cur.execute("""INSERT INTO saas_dialog_rollout(tenant_id,mode,activated_at,admission_enabled,generation)
          VALUES(%s,'active',now(),true,1)""",(A,))
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata)
          VALUES(%s,'beinsystems_operator','connected',%s::jsonb)""",
          (A,json.dumps({k:v for k,v in CREDENTIALS.items() if k!='token'})))
        sync.snapshot(cur,A,CREDENTIALS,widget._routes([CHAT],CREDENTIALS),'integration')
        cur.execute("UPDATE saas_widget_sources SET started_at=now()-interval '2 minutes'")
        cur.execute("UPDATE saas_ai_agents SET scopes=%s::jsonb WHERE id=%s",
            (json.dumps([{'provider':'operator_widget','channel_id':instance}]),AGENT))
    db.commit()
    def ingest(messages, *, requested, observed=True):
        with db.cursor() as cur:
            cur.execute("SELECT * FROM saas_widget_dialogs WHERE "+sync.KEY,key)
            sync.ingest(cur,cur.fetchone(),messages,False,
              observation=(generation,requested) if observed else None)
        db.commit()
    def row(mid, time, sender='client', text='Synthetic evidence'):
        return {'id':str(mid),'name':'Purposely ignored','sender':sender,'text':text,
                'created_at':time.isoformat(),'attachment':False}
    start=datetime.now(timezone.utc)
    first=row(10,start-timedelta(seconds=2),text='Before acceptance')
    ingest([first],requested=start-timedelta(seconds=1))
    # Re-reading the previously witnessed head proves its complete overlap.
    ingest([first],requested=start,observed=case!='old_accept')
    work=db.execute("SELECT version FROM saas_widget_dialogs")[0]['version']
    db.commit()
    request_id=str(uuid.uuid4())
    receipt=queue.mutate(PROFILE,{**route,'action':'accept','request_id':request_id,'expected_revision':work})
    assert 'training_window' not in receipt
    binding=str(uuid.uuid4())
    with db.cursor() as cur:
        options=manage(cur,PROFILE,route)
        assert options['current_agent_id'] is None and [a['id'] for a in options['agents']]==[AGENT]
        command={**route,'agent_id':AGENT,'request_id':binding,'expected_revision':options['revision'],
                 'route_revision':options['route_revision']}
        if case!='no_binding':
            saved_binding=manage(cur,PROFILE,command,write=True)
            assert saved_binding['state']=='paused' and saved_binding['agent_id']==AGENT
            assert manage(cur,PROFILE,command,write=True)['replayed']
    db.commit()
    accepted=datetime.fromisoformat(receipt['operator_event']['at'])
    if case!='old_accept':
        saved=db.execute("SELECT payload FROM saas_tenant_audit_events WHERE id=%s",(request_id,))[0]['payload']
        assert saved['training_window']['high_id']==10 and saved['training_window']['accepted_at']==accepted.isoformat()
    else:
        assert 'training_window' not in db.execute("SELECT payload FROM saas_tenant_audit_events WHERE id=%s",(request_id,))[0]['payload']
    cutoff=accepted+timedelta(seconds=6)
    route={**route,'source_revision':_scope_revision(generation,15,identity)}
    if case=='valid':
        click=str(uuid.uuid4())
        with db.cursor() as cur:
            pinned=pin_click(cur,PROFILE,route,click,received_at=cutoff)
            assert pinned[1]==cutoff
            with pytest.raises(TenantLinearError,match='training_widget_waiting_for_head'):
                read_window(cur,PROFILE,route,cutoff=pinned[1])
        db.commit()
    if case=='http':
        exchange=_widget_training_http(db,monkeypatch,route,cutoff)
        exchange(first=True)
    new=row(11,accepted+timedelta(seconds=1))
    outgoing=row(12,accepted+timedelta(seconds=2),'operator')
    later=row(13,accepted+timedelta(seconds=8),text='After click')
    ingress=[first,new,later]
    if case=='unproved_staff':ingress.append(outgoing)
    ingest(ingress,requested=cutoff+timedelta(seconds=3))
    with db.cursor() as cur:
        cur.execute("""UPDATE saas_widget_messages SET first_seen_at=%s WHERE mid IN (11,12)""",
          (cutoff+(timedelta(seconds=1) if case=='late_message' else -timedelta(seconds=1)),))
        cur.execute("UPDATE saas_widget_messages SET first_seen_at=%s WHERE mid=13",(cutoff+timedelta(seconds=4),))
        if case=='partial':
            cur.execute("UPDATE saas_widget_dialogs SET before_id=5")
        if case=='generation':
            cur.execute("UPDATE saas_widget_dialogs SET training_checked_generation='another'")
        if case=='transfer':
            cur.execute("""INSERT INTO saas_tenant_audit_events(id,tenant_id,actor_telegram_id,action,entity_type,entity_id,payload)
                VALUES(%s,%s,11,'widget_transfer','operator_widget_dialog',%s,
                    jsonb_build_object('work_version',(SELECT version FROM saas_widget_dialogs)))""",
              (str(uuid.uuid4()),A,queue.event_key(key)))
    db.commit()
    route={**route,'source_revision':_scope_revision(generation,15,identity)}
    if case=='http':
        exchange(first=False)
        return
    with db.cursor() as cur:
        if case not in ('valid','unproved_staff'):
            with pytest.raises(TenantLinearError): read_window(cur,PROFILE,route,cutoff=cutoff)
        else:
            if case=='valid':
                assert pin_click(cur,PROFILE,route,click,received_at=cutoff+timedelta(seconds=60))==pinned
            result=read_window(cur,PROFILE,route,cutoff=cutoff)
            assert result['acceptance_id']==request_id
            assert result['assignment']['assignment_id']==binding
            assert [m['mid'] for m in result['messages']]==([11,12] if case=='unproved_staff' else [11])
            assert [m['role'] for m in result['messages']]==(['customer','unverified'] if case=='unproved_staff' else ['customer'])

def _widget_training_http(db,monkeypatch,route,cutoff):
    import asyncio
    from logging import getLogger
    from aiohttp import web
    from aiohttp.test_utils import TestClient,TestServer
    from unittest.mock import Mock
    import tenant_knowledge_candidates_api as api
    import tenant_knowledge_candidates_service as service
    import tenant_knowledge_candidates_store as store
    from test_knowledge_candidates import model_card
    from test_tenant_support_inbox import AGENT

    now=cutoff
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)
    monkeypatch.setattr(api,'datetime',Clock)
    for module in (store,service):
        monkeypatch.setattr(module,'_connect',lambda:db)
    monkeypatch.setattr(service,'choose_api_credential',lambda *a:('synthetic-key','platform'))
    monkeypatch.setattr(service,'platform_model_allowed',lambda *a:True)
    monkeypatch.setattr(service,'platform_token_limit',lambda *a:0)
    monkeypatch.setattr(service,'platform_model',lambda:'test-model')
    monkeypatch.setattr('tenant_ai_spend_budget.reserve',lambda *a,**kw:None)
    monkeypatch.setattr('tenant_ai_spend_budget.settle',lambda *a,**kw:None)
    generate=Mock(return_value=(json.dumps({'suitable':True,'reason':'Reusable synthetic guidance','cards':[model_card(('m1',),confirmed=False)]}),
                                {'input_tokens':40,'output_tokens':20,'total_tokens':60}))
    monkeypatch.setattr(service,'generate',generate)
    db.execute("UPDATE saas_ai_agents SET model='test-model' WHERE id=%s",(AGENT,))
    db.commit()
    base='https://operator.test'
    request={k:route[k] for k in ('provider','channel_id','conversation_id','lead_id')}
    request.update(request_id=str(uuid.uuid4()),expected_tenant_id=A,expected_user_id=11)
    expected='?expected_tenant_id='+A+'&expected_user_id=11'

    async def call(first):
        nonlocal now
        app=web.Application()
        member=lambda _:PROFILE
        log=getLogger('test.widget.training')
        app.router.add_post('/submit',api.handler(member,base,log,'operator_episode_submit'))
        app.router.add_get('/cases',api.handler(member,base,log))
        app.router.add_get('/cases/{candidate_id}',api.handler(member,base,log,'candidate'))
        app.router.add_post('/cases/{candidate_id}/publish',api.handler(member,base,log,'publish_guidance'))
        async with TestClient(TestServer(app)) as client:
            headers={'Origin':base}
            if first:
                forged=await client.post('/submit',json={**request,'source_revision':'b'*64},headers=headers)
                assert forged.status==400
            else:
                now=cutoff+timedelta(seconds=60)
            response=await client.post('/submit',json=request,headers=headers)
            result=await response.json()
            assert response.status==200,result
            if first:
                assert result['result']=={'request':{'status':'waiting_for_history'},'candidate_count':0}
                assert not generate.called
                return
            assert result['result']['request']['execution_status']=='completed',(result,db.execute('SELECT error_code FROM saas_knowledge_extractions'))
            assert result['result']['candidate_count']==1 and generate.call_count==1
            assert route['conversation_id'] not in str(result)
            retry=await client.post('/submit',json=request,headers=headers)
            assert (await retry.json())['result']['already_submitted'] and generate.call_count==1
            visible=await client.get('/cases'+expected)
            card=(await visible.json())['result']['candidates'][0]
            assert card['source_route']=={'provider':'operator_widget'} and card['external_training_review']
            path='/cases/'+card['id']
            detail=await client.get(path+expected)
            data=await detail.json()
            assert detail.status==200,data
            candidate=data['result']['candidate']
            evidence=data['result']['evidence']
            assert candidate['training_target']['agent_id']==AGENT
            assert len(evidence)==1 and evidence[0]['provider']=='operator_widget'
            assert 'After click' not in str(data)
            update={'expected_version':candidate['version'],'agent_ids':[AGENT],
                    'expected_tenant_id':A,'expected_user_id':11}
            wrong=await client.post(path+'/publish',json={**update,'agent_ids':[str(uuid.uuid4())]},headers=headers)
            assert wrong.status==409
            publish=await client.post(path+'/publish',json=update,headers=headers)
            assert publish.status==200,await publish.text()
            assert (await publish.json())['result']['candidate']['status']=='knowledge_published'
            db.execute("UPDATE saas_widget_dialogs SET operator_id=22")
            db.commit()
            assert (await client.get(path+expected)).status in (403,409)
    return lambda first:asyncio.run(call(first))
