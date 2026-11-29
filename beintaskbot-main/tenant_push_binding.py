"""Opaque browser audience proof, in addition to the authenticated device lookup."""
import hashlib

DEVICE_COOKIE = "tenant_push_device"
BINDING_COOKIE = "tenant_push_browser"
BINDING_TTL = 365 * 24 * 60 * 60


def audience_key(tenant, actor, device_id):
    scope = f"beintaskbot-push:{tenant}:{actor}:{device_id}"
    return hashlib.sha256(scope.encode()).hexdigest()
