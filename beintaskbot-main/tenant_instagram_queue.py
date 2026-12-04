"""Lightweight queue cursor. No provider data is sent on the invalidation channel."""
import hashlib
import json
import re

from tenant_instagram_source import source_for
from tenant_instagram_work import principal
from tenant_linear_policy import TenantLinearError
from tenant_operator_api import GroupWorkUpdates
from tenant_platform_core import _connect

updates = GroupWorkUpdates(timeout=10, reject_when_full=True)


def validate_known(value):
    if value is not None and not re.fullmatch(r'[0-9a-f]{64}',value):
        raise TenantLinearError('invalid_request',400)
    return value


def read(profile, source):
    """Check the current grant again, then observe committed source events."""
    with _connect() as conn, conn.cursor() as cur:
        tenant, actor, current=principal(cur,profile)
        if source!=source_for(tenant):
            raise TenantLinearError('source_unavailable',404)
        # Primary-key lookup, independent of lifetime inbox event volume.
        cur.execute("""SELECT revision::text AS revision FROM saas_instagram_queue_revision
            WHERE tenant_id=%s AND source_id=%s""",(tenant,source))
        lifecycle=cur.fetchone()
        cur.execute("SELECT to_regclass('saas_instagram_notice_cursor') IS NOT NULL AS ready")
        arrival=None
        if cur.fetchone()['ready']:
            cur.execute("""SELECT generation,position,since_us FROM saas_instagram_notice_cursor
                WHERE tenant_id=%s AND source_id=%s""",(tenant,source))
            arrival=cur.fetchone()
        revision=hashlib.sha256(json.dumps([tenant,actor,source,lifecycle,arrival],sort_keys=True).encode()).hexdigest()
        return {'revision':revision}
