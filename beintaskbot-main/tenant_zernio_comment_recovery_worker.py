"""Unmounted, explicit work-unit runner for read-only TikTok comment recovery.

No polling, scheduler, API route, notification, AI, or shared dispatch. An
internal caller requests exactly one scoped work unit and can decide later
whether to enqueue another after the store has committed its continuation.
"""
import hmac
import os
import re

import aiohttp

from tenant_linear_policy import TenantLinearError
from tenant_zernio_client import ProtocolError, ZernioClient
from tenant_zernio_comment_read import TikTokCommentReader
import tenant_zernio_comment_recovery_store as store
from tenant_zernio_webhook import Receiver, configured_receiver
from worker_crm_capacity import session_io

ENABLED = "ZERNIO_TIKTOK_COMMENT_RECOVERY_ENABLED"
READ_CREDENTIAL = "ZERNIO_TIKTOK_COMMENT_READ_API_KEY"


def _scope(identity):
    if type(identity) is Receiver:
        return (*identity.scope,identity.account_id)


def _config(expected, env):
    if env.get(ENABLED)!="1" or _scope(expected) is None:
        return None
    config=configured_receiver(env)
    if _scope(config)!=_scope(expected):
        return None
    key=env.get(READ_CREDENTIAL)
    if not isinstance(key,str) or not re.fullmatch(r"[\x21-\x7e]{16,2048}",key):
        return None
    # The account-management credential is never a substitute for the
    # separately provisioned provider GET-only credential.
    account_key=env.get("ZERNIO_API_KEY")
    if isinstance(account_key,str) and account_key.isascii() and hmac.compare_digest(key,account_key):
        return None
    return config,key


class _GetOnlyZernioClient(ZernioClient):
    async def _request(self, method, path, *, params=None, payload=None, data=None, key=None):
        # Fence accidental future use of writer methods or an unrelated
        # provider endpoint, independently of the provider key's read scope.
        if (method!="GET" or not isinstance(path,str)
                or path!="/posts" and not re.fullmatch(r"/inbox/comments/[1-9][0-9]{0,24}",path)
                or not isinstance(params,dict) or params.get("accountId")!=self.account_id
                or path=="/posts" and (params.get("platform")!="tiktok"
                                       or params.get("source") not in ("external","zernio"))
                or payload is not None or data is not None or key is not None):
            raise ProtocolError("comment_recovery_get_only")
        return await super()._request(method,path,params=params)


class CommentRecoveryWorker:
    def __init__(self, *, connection=None, env=None, db_runner=None, session_factory=None):
        if connection is None:
            from tenant_platform_core import _connect
            connection=_connect
        self._connection=connection
        self._env=os.environ if env is None else env
        self._db_run=session_io.run if db_runner is None else db_runner
        self._session_factory=aiohttp.ClientSession if session_factory is None else session_factory
        # The application should instantiate once per process/event loop.
        # Commit-time CAS still prevents duplicate path writes across processes.
        self._busy=False

    def _load(self, profile, config, collection, video, parent):
        with self._connection() as conn,conn.cursor() as cur:
            return store.load(cur,profile,config,collection=collection,video=video,parent=parent)

    def _apply(self, profile, config, checked):
        with self._connection() as conn,conn.cursor() as cur:
            return store.apply(cur,profile,config,checked)

    async def run_unit(self, expected, profile, *, collection, video=None, parent=None):
        """One exact GET or no-op. Provider and DB errors are not retried."""
        options=_config(expected,self._env)
        if options is None:
            return "disabled"
        if self._busy:
            return "busy"
        self._busy=True
        try:
            config,read_key=options
            # No use of claimed request role or owner override; the store
            # re-reads the active authoritative owner before and after I/O.
            try:
                actor={"tenant_id":str(profile["tenant_id"]),"telegram_id":int(profile["telegram_id"])}
            except (KeyError,TypeError,ValueError,OverflowError):
                raise TenantLinearError("comment_recovery_unavailable",404) from None
            plan=await self._db_run(self._load,actor,config,collection,video,parent)
            if plan is None:
                return "exhausted"
            current=_config(expected,self._env)
            if current is None or not hmac.compare_digest(current[1],read_key):
                return "stale"
            # Read is asynchronous, bounded by the reader, and no DB locks
            # or transaction are held across this section.
            async with self._session_factory(trust_env=False) as session:
                # Recent aiohttp versions retry a dropped connection for
                # idempotent verbs even with redirects disabled. A work unit
                # uses a fresh session and disables that optional retry guard.
                if hasattr(session,"_retry_connection"):
                    session._retry_connection=False
                client=_GetOnlyZernioClient(session,read_key,config.account_id)
                reader=TikTokCommentReader(client,account_id=config.account_id,source_context=plan.source_context)
                checked=await store.read_page(reader,plan)
            current=_config(expected,self._env)
            if current is None or not hmac.compare_digest(current[1],read_key):
                return "stale"
            return await self._db_run(self._apply,actor,current[0],checked)
        finally:
            self._busy=False
