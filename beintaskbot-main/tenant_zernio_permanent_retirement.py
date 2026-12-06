"""Persistence for verified, irreversible retirement of an exact legacy sender.

Only an offline operator may record this after infrastructure verification;
no application request, environment flag or legacy heartbeat can create it.
"""

from tenant_zernio_outbox import OutboxError, _fence, _id, _uuid


def migrate(cur):
    # Explicit cutover migration, never called by the application request path.
    cur.execute("""CREATE TABLE IF NOT EXISTS saas_zernio_tiktok_permanent_retirements (
        receipt_id uuid PRIMARY KEY REFERENCES
          saas_zernio_tiktok_send_fences(legacy_fence_receipt) ON DELETE CASCADE,
        tenant_id uuid NOT NULL,
        source_id uuid NOT NULL,
        incarnation uuid NOT NULL,
        account_id text NOT NULL,
        old_account_id uuid NOT NULL,
        old_generation text NOT NULL,
        deleted_resource_id uuid NOT NULL,
        verification_reference text NOT NULL,
        recorded_at timestamptz NOT NULL DEFAULT now()
    )""")


def is_permanently_retired(cur, exact):
    cur.execute("""SELECT to_regclass('saas_zernio_tiktok_permanent_retirements') IS NOT NULL
                        AND to_regclass('saas_zernio_tiktok_send_fences') IS NOT NULL AS ready""")
    if not cur.fetchone()["ready"]:
        return False
    cur.execute("""SELECT 1 FROM saas_zernio_tiktok_permanent_retirements r
        JOIN saas_zernio_tiktok_send_fences f ON
          (r.tenant_id,r.source_id,r.incarnation,r.account_id,r.receipt_id)=
          (f.tenant_id,f.source_id,f.incarnation,f.account_id,f.legacy_fence_receipt)
        JOIN saas_zernio_tiktok_bindings b ON
          (f.tenant_id,f.source_id,f.incarnation,f.account_id)=
          (b.tenant_id,b.source_id,b.incarnation,b.account_id)
        WHERE (r.tenant_id,r.source_id,r.incarnation,r.account_id)=(%s::uuid,%s::uuid,%s::uuid,%s)
          AND f.state='enabled' AND b.state='active'""", exact)
    return cur.fetchone() is not None


def record_verified(cur, exact, *, old_account_id, old_generation, deleted_resource_id, verification_reference):
    """Offline operator only, after independently verifying destruction and revocation.

    The caller must verify removal of the exact exclusive legacy resource,
    permanent denial of its send/pair credentials on remaining shared hosts,
    no old in-flight sends, and removal of its auto-provisioning route. Record
    the operation/audit reference, not a secret or application conversation.
    This upgrades the existing fence; it never creates or enables a fence.
    """
    tenant, source, incarnation, account = exact
    route = tuple(map(_uuid, (tenant, source, incarnation)))
    account = _id(account)
    old_account_id, deleted_resource_id = map(_uuid, (old_account_id, deleted_resource_id))
    old_generation, verification_reference = map(_id, (old_generation, verification_reference))
    if _fence(cur, route, lock="UPDATE")!=account:
        raise OutboxError("binding_changed")
    cur.execute("""INSERT INTO saas_zernio_tiktok_permanent_retirements
         (receipt_id,tenant_id,source_id,incarnation,account_id,old_account_id,
          old_generation,deleted_resource_id,verification_reference)
       SELECT f.legacy_fence_receipt,f.tenant_id,f.source_id,f.incarnation,f.account_id,
          r.old_account_id,r.old_generation,%s::uuid,%s
       FROM saas_zernio_tiktok_send_fences f
       JOIN saas_zernio_tiktok_staff_retirement r ON
          (r.tenant_id,r.source_id,r.incarnation,r.account_id,r.receipt_id)=
          (f.tenant_id,f.source_id,f.incarnation,f.account_id,f.legacy_fence_receipt)
       WHERE (f.tenant_id,f.source_id,f.incarnation,f.account_id)=(%s::uuid,%s::uuid,%s::uuid,%s)
          AND (r.old_account_id,r.old_generation)=(%s::uuid,%s)
          AND f.state='enabled' AND r.stopped AND r.queue_empty AND r.pairing_and_send_off
       ON CONFLICT (receipt_id) DO NOTHING
       RETURNING receipt_id""",
       (deleted_resource_id, verification_reference, *route, account, old_account_id, old_generation))
    if not cur.fetchone():
        raise OutboxError("permanent_retirement_unmatched_or_already_recorded")
