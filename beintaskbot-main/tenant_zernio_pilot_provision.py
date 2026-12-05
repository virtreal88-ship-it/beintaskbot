"""Fresh @beinclo read-pilot provisioning. Explicit operator CLI, never a web route."""
import argparse
import asyncio
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import sys
from uuid import UUID

import aiohttp
from psycopg.conninfo import conninfo_to_dict

from tenant_scoped_access import ACTIVE_TENANT_STATUSES
from tenant_zernio_client import ZernioClient
from tenant_zernio_comments_api import ENABLED as COMMENTS_ENABLED
from tenant_zernio_dialog_api import ENABLED as DIALOGS_ENABLED
import tenant_zernio_inbox as inbox
import tenant_zernio_projection as projection
from tenant_zernio_projection_worker import ENABLED as PROJECTION_ENABLED
from tenant_zernio_webhook import configured_receiver

HANDLE = "beinclo"
CERTIFIED_STAGES = ("plan", "stage", "activate")


class ProvisionError(ValueError):
    """Never contains actual IDs, settings, tokens or provider responses."""


def fail(code):
    raise ProvisionError(code)


def uuid_value(value):
    try:
        candidate = UUID(value)
    except (TypeError, ValueError, AttributeError):
        return fail("scope_invalid")
    if not candidate.int or str(candidate) != value:
        return fail("scope_invalid")
    return value


@dataclass(frozen=True)
class Pilot:
    tenant: str
    source: str
    account: str
    owner: int

    def __post_init__(self):
        uuid_value(self.tenant)
        uuid_value(self.source)
        if not re.fullmatch(r"[a-f0-9]{24}", self.account):
            fail("scope_invalid")
        if type(self.owner) is not int or not 0 < self.owner < 2**63:
            fail("scope_invalid")


def validate_environment(pilot, env, *, stage):
    expected = (env.get("ZERNIO_TIKTOK_TENANT_ID"),env.get("ZERNIO_TIKTOK_SOURCE_ID"),
                env.get("ZERNIO_TIKTOK_ACCOUNT_ID"))
    if expected != (pilot.tenant,pilot.source,pilot.account):
        fail("deployment_scope_mismatch")
    legacy = (env.get("TIKTOK_PILOT_TENANT_ID"),env.get("TIKTOK_PILOT_ACCOUNT_ID"))
    if legacy[0] == pilot.tenant and legacy[1] != pilot.source:
        fail("known_crm_source_mismatch")
    if env.get("TIKTOK_PILOT_ENABLED") == "1" and (not legacy[0] or legacy[0] == pilot.tenant):
        fail("legacy_sender_not_fenced")
    if any(v == "1" and k.startswith("ZERNIO_TIKTOK_") and
           ("SEND" in k or "OUTBOX" in k) for k,v in env.items()):
        fail("sending_not_allowed")
    if stage == "stage" and any(env.get(flag) == "1" for flag in (
        "ZERNIO_TIKTOK_WEBHOOK_ENABLED", PROJECTION_ENABLED, DIALOGS_ENABLED, COMMENTS_ENABLED)):
        fail("stage_requires_dark_flags")


async def verify_provider(pilot, client):
    # Official account list supports exact ObjectId search. No cross-account fallback.
    listing = await client._request("GET","/accounts",params={
        "platform":"tiktok","status":"connected","search":pilot.account,"limit":2})
    accounts = listing.get("accounts")
    paging = listing.get("pagination")
    if (not isinstance(accounts,list) or len(accounts)!=1 or not isinstance(accounts[0],dict)
            or listing.get("warning") or
            paging is not None and (not isinstance(paging,dict) or paging.get("nextCursor"))):
        return fail("provider_account_unverified")
    found = accounts[0]
    if (found.get("_id") != pilot.account or found.get("platform") != "tiktok"
            or found.get("username") not in {HANDLE,"@"+HANDLE} or found.get("isActive") is not True
            or found.get("needsReconnection") is True or found.get("enabled") is False):
        return fail("provider_account_unverified")
    health = await client._request("GET",f"/accounts/{pilot.account}/health")
    token = health.get("tokenStatus")
    if (health.get("accountId") != pilot.account or health.get("platform") != "tiktok"
            or health.get("username") not in {HANDLE,"@"+HANDLE}
            or health.get("status") != "healthy" or not isinstance(token,dict)
            or token.get("valid") is not True or token.get("needsRefresh") is True):
        return fail("provider_health_unverified")
    return True


async def live_provider_check(pilot, key):
    async with aiohttp.ClientSession(trust_env=False) as session:
        return await verify_provider(pilot,ZernioClient(session,key,pilot.account))


def _owner(cur,pilot):
    cur.execute("""SELECT 1 AS valid FROM saas_tenants t JOIN saas_tenant_members m
        ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
        WHERE t.id=%s::uuid AND t.owner_telegram_id=%s AND m.active
          AND m.role='owner' AND t.status=ANY(%s::text[]) FOR SHARE OF t,m""",
        (pilot.tenant,pilot.owner,sorted(ACTIVE_TENANT_STATUSES)))
    if not cur.fetchone():
        fail("crm_owner_unverified")


def _binding(cur, pilot):
    cur.execute("""SELECT account_id,incarnation::text,state FROM saas_zernio_tiktok_bindings
        WHERE tenant_id=%s::uuid AND source_id=%s::uuid FOR UPDATE""", (pilot.tenant,pilot.source))
    return cur.fetchone()


def stage_binding(connection, pilot, *, confirmed):
    if confirmed is not True:
        return fail("provider_account_unverified")
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='2s'")
        cur.execute("SET LOCAL statement_timeout='15s'")
        _owner(cur,pilot)
        inbox.migrate(cur)
        projection.migrate(cur)
        existing=_binding(cur,pilot)
        if existing is not None:
            if existing["state"] != "staged" or existing["account_id"] != pilot.account:
                return fail("fresh_binding_conflict")
            return existing["incarnation"]
        return inbox.prepare_binding(cur,pilot.tenant,pilot.source,pilot.account)


def activate_binding(connection, pilot, epoch, env, *, confirmed):
    if confirmed is not True:
        return fail("provider_account_unverified")
    _activate_config(pilot, epoch, env)
    with connection() as conn, conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout='2s'")
        cur.execute("SET LOCAL statement_timeout='10s'")
        _owner(cur,pilot)
        existing=_binding(cur,pilot)
        if (existing is None or existing["incarnation"] != epoch
                or existing["account_id"] != pilot.account or existing["state"] not in {"staged","active"}):
            return fail("fresh_binding_conflict")
        if existing["state"] == "active":
            return "already_active"
        # No test transport send. A committed signed native event is necessary;
        # provider's generic 'webhook.test' is not persisted and does not count.
        cur.execute("""SELECT 1 AS valid FROM saas_zernio_tiktok_inbox
            WHERE tenant_id=%s::uuid AND source_id=%s::uuid AND account_id=%s AND incarnation=%s::uuid
              AND state='pending' AND live_arrival=false AND kind IN ('message.received','comment.received')
            LIMIT 1""",(pilot.tenant,pilot.source,pilot.account,epoch))
        if not cur.fetchone():
            return fail("signed_inbound_not_observed")
        inbox.set_active(cur,pilot.tenant,pilot.source,epoch,active=True)
        return "active"


def _activate_config(pilot, epoch, env):
    validate_environment(pilot, env, stage="activate")
    cfg = configured_receiver(env)
    if (cfg is None or cfg.scope != (pilot.tenant,pilot.source,uuid_value(epoch))
            or cfg.account_id != pilot.account or env.get(PROJECTION_ENABLED) != "1"
            or not any(env.get(flag)=="1" for flag in (DIALOGS_ENABLED,COMMENTS_ENABLED))):
        fail("read_only_rollout_unverified")


def _check_storage(path):
    if not path.is_absolute() or path.parent.resolve() != path.parent:
        return fail("private_receipt_directory_required")
    m=path.parent.lstat()
    if not stat.S_ISDIR(m.st_mode) or stat.S_IMODE(m.st_mode)!=0o700 or m.st_uid!=os.geteuid():
        return fail("private_receipt_directory_required")


def _receipt(pilot, epoch):
    return {"version":1, "tenant":pilot.tenant, "source":pilot.source,
            "account":pilot.account,"owner":pilot.owner,"incarnation":uuid_value(epoch)}


def write_receipt(path,pilot,epoch):
    _check_storage(path)
    with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),"w") as handle:
        handle.write(json.dumps(_receipt(pilot,epoch),separators=(",",":"))+"\n")
        handle.flush()
        os.fsync(handle.fileno())


def read_receipt(path,pilot):
    _check_storage(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as handle:
        m=os.fstat(handle.fileno())
        if (not stat.S_ISREG(m.st_mode) or m.st_uid!=os.geteuid() or stat.S_IMODE(m.st_mode)!=0o600
                or not 0<m.st_size<=1024):
            return fail("private_receipt_required")
        doc=json.loads(handle.read(1025))
    if not isinstance(doc,dict) or doc != _receipt(pilot,doc.get("incarnation")):
        return fail("receipt_scope_mismatch")
    return doc["incarnation"]


class QuietParser(argparse.ArgumentParser):
    def error(self, _message):
        # argparse normally copies unrecognized tokens and invalid values.
        self.exit(2, "Invalid TikTok provisioning arguments. Use --help.\n")


def main(argv=None):
    parser=QuietParser(description=__doc__)
    parser.add_argument("action",choices=CERTIFIED_STAGES)
    for value in ("tenant","source","account"):
        parser.add_argument("--"+value, required=True)
    parser.add_argument("--owner",required=True,type=int)
    parser.add_argument("--receipt",type=Path)
    parser.add_argument("--apply",action="store_true")
    parser.add_argument("--use-deployed-epoch",action="store_true")
    args=parser.parse_args(argv)
    try:
        pilot=Pilot(args.tenant,args.source,args.account,args.owner)
        if args.action=="plan":
            if args.apply or args.receipt is not None or args.use_deployed_epoch:
                return fail("plan_is_offline")
            print("Fresh TikTok read-only plan validated (offline; no writes).")
            return 0
        if (not args.apply
                or args.use_deployed_epoch and (args.action!="activate" or args.receipt is not None)
                or not args.use_deployed_epoch and args.receipt is None):
            return fail("explicit_apply_and_private_receipt_required")
        validate_environment(pilot,os.environ,stage=args.action)
        if args.action=="stage":
            _check_storage(args.receipt)
            if args.receipt.exists() or args.receipt.is_symlink():
                return fail("receipt_already_exists")
        else:
            epoch=(uuid_value(os.environ.get("ZERNIO_TIKTOK_INCARNATION"))
                   if args.use_deployed_epoch else read_receipt(args.receipt,pilot))
            _activate_config(pilot,epoch,os.environ)
        proof=asyncio.run(live_provider_check(pilot,os.environ.get("ZERNIO_API_KEY")))
        from tenant_platform_core import _connect
        dsn=conninfo_to_dict(os.environ["DATABASE_URL"])
        if (dsn.get("host")!="postgres.railway.internal" or dsn.get("port","5432")!="5432"
                or dsn.get("hostaddr")):
            return fail("private_crm_database_required")
        def connection():
            return _connect(sslmode="require",connect_timeout=4)
        if args.action=="stage":
            epoch=stage_binding(connection,pilot,confirmed=proof)
            write_receipt(args.receipt,pilot,epoch)
            print("Fresh TikTok binding staged; read-only activation not applied.")
        else:
            activate_binding(connection,pilot,epoch,os.environ,confirmed=proof)
            print("Exact TikTok binding active for owner reads only.")
        return 0
    except ProvisionError as error:
        # Only code-owned constant reasons come from ProvisionError.
        print(f"TikTok provisioning stopped: {error}.",file=sys.stderr)
        return 1
    except Exception:
        # Keep exception text out: SQL errors and provider errors can include values.
        print("TikTok provisioning not confirmed. Review preflight; no send or legacy operation was attempted.",file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
