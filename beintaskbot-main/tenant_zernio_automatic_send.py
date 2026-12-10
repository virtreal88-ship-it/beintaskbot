"""Send one already-authorized text turn through the existing Zernio outbox."""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import tenant_zernio_outbox as outbox
from tenant_zernio_client import APIError, ProtocolError
from tenant_zernio_direct_fresh_guard import _latest, read_pilot_identity
from tenant_zernio_direct_work import _at
from tenant_zernio_dispatch import CurrentSendAccess, dispatch_automatic_lease
from tenant_zernio_staff_reply import _remaining_local
from tenant_zernio_permanent_retirement import is_permanently_retired


async def send_turn(receiver, job, snapshot, text, *, transaction, current, client):
    scope = receiver.scope
    route = (*scope, receiver.account_id, job["conversation_id"])
    thread = job["conversation_id"]
    request = str(job["request_id"])
    agent = snapshot["agent"]
    if not isinstance(text,str) or not text.strip() or len(text.encode("utf-8")) > 1000:
        return "skipped", "invalid_reply"
    try:
        identity = await read_pilot_identity(client,route)
    except (APIError, ProtocolError, ValueError, OSError, TimeoutError):
        return "skipped", "provider_identity_unavailable"
    if not identity or identity.route != route:
        return "skipped", "provider_identity_unavailable"

    def authority(cur):
        now=datetime.now(timezone.utc)
        proof, reason = current(cur,job,now)
        if (not proof or proof["fingerprint"]!=snapshot["fingerprint"]
                or not now-timedelta(seconds=30)<=identity.checked_at<=now
                or not is_permanently_retired(cur,route[:4])):
            return None
        inbound=_latest(cur,receiver,thread)
        if (not inbound or inbound["platform_message_id"]!=job["inbound_id"]
                or inbound["participant_id"]!=identity.participant
                or _at(inbound["sent_at"])!=_at(job["inbound_at"])):
            return None
        cur.execute("SELECT owner_telegram_id FROM saas_tenants WHERE id=%s::uuid AND status='active' FOR SHARE",(scope[0],))
        owner=(cur.fetchone() or {}).get("owner_telegram_id")
        # The existing actor column records the current company's authority;
        # agent_ref/version identify the sending principal, never an employee claim.
        return int(owner) if owner and int(owner)>0 else None

    def check(cur,command,body):
        owner=authority(cur)
        if (owner is None or command.actor!=owner or command.request_id!=request
                or command.conversation!=thread or command.provider_conversation!=thread
                or command.account!=receiver.account_id or command.agent_ref!=agent["id"]
                or command.agent_version!=agent["version"] or body!={"text":text}):
            return None
        inbound=_at(job["inbound_at"])
        if not _remaining_local(cur,receiver,command,inbound):
            return None
        return CurrentSendAccess(command,True,True,inbound,None,provider_owns_quota=True)

    def prepare(cur):
        # Take route lock before validating conversation policy, as the permit does.
        outbox.bind_verified_route(cur,*scope,thread,thread,identity_receipt=uuid4(),
            verify_identity=lambda _cur,s,a,i,p,_r:(*s,a,i)==route and i==p)
        outbox._route(cur,scope,thread,lock="UPDATE")
        owner=authority(cur)
        if owner is None:
            return None, None
        item=outbox.enqueue(cur,*scope,thread,request,owner,job["work_revision"],text=text,
            agent_ref=agent["id"],agent_version=agent["version"],
            authorize=lambda c,cmd,body: check(c,cmd,body) is not None)
        lease=outbox.claim(cur,*scope,request_id=request) if item["state"]=="queued" else None
        return item, lease

    try:
        item, lease=await transaction(prepare)
    except outbox.OutboxError as error:
        return "skipped", str(error) if str(error) in {"sender_disabled","binding_changed","send_not_authorized"} else "outbox_not_ready"
    if not item:
        return "skipped","turn_changed"
    if not lease:
        if item["state"]=="accepted":
            return "sent",None
        if item["state"]=="cancelled":
            return "skipped","outbox_cancelled"
        return "unknown","outbox_receipt_unavailable"
    result=await dispatch_automatic_lease(scope,request,lease["lease_token"],agent_id=agent["id"],
        agent_version=agent["version"],transaction=transaction,load_current=check,client=client)
    return {"accepted":"sent","cancelled":"skipped"}.get(result["state"],"unknown"),result.get("reason")
