"""Expose only current, authorized Zernio pilot capabilities."""
import os

from psycopg import Error as PostgresError

from tenant_linear_policy import TenantLinearError
from tenant_zernio_comments_api import ENABLED as COMMENTS_ENABLED
from tenant_zernio_dialog_api import ENABLED as DIALOGS_ENABLED, staff_receiver
from tenant_zernio_dialog_read import _context
from tenant_zernio_webhook import configured_receiver


def candidate(profile, env=None):
    if not profile or profile.get("role") != "owner" or profile.get("active") is False:
        return None
    env = os.environ if env is None else env
    dialogs = env.get(DIALOGS_ENABLED) == "1"
    comments = env.get(COMMENTS_ENABLED) == "1"
    if not (dialogs or comments) or (scope := configured_receiver(env)) is None:
        return None
    if str(profile.get("tenant_id")) != scope.tenant_id:
        return None
    return scope, dialogs, comments


def configured_capability(profile, *, env=None, connection=None):
    options=candidate(profile,env)
    if options is None:
        return None
    scope,dialogs,comments=options
    if connection is None:
        from tenant_platform_core import _connect
        connection = _connect
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1000ms'")
            cur.execute("SET LOCAL statement_timeout='2000ms'")
            _context(cur, profile, scope.source_id, scope.account_id, scope.incarnation,
                     fresh_scope=scope)
    except (TenantLinearError, PostgresError):
        return None
    return {"source_id":scope.source_id, "dialogs":dialogs, "comments":comments}


def staff_candidate(profile, env=None):
    if (not profile or profile.get("role")=="owner" or profile.get("active") is not True):
        return None
    scope=staff_receiver(os.environ if env is None else env)
    return scope if scope and str(profile.get("tenant_id"))==scope.tenant_id else None


def configured_staff_capability(profile, *, env=None, connection=None):
    scope=staff_candidate(profile,env)
    if scope is None:
        return None
    from tenant_zernio_dialog_read import _staff
    if connection is None:
        from tenant_platform_core import _connect
        connection=_connect
    try:
        with connection() as conn, conn.cursor() as cur:
            cur.execute("SET LOCAL lock_timeout='1000ms'")
            cur.execute("SET LOCAL statement_timeout='2000ms'")
            _staff(cur,profile,scope)
    except (TenantLinearError,PostgresError):
        return None
    return {"source_id":scope.source_id,"dialogs":True,"comments":False,"staff_read":True}
