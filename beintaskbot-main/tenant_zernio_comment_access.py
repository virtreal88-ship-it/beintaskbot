"""Current exact-source access to the public TikTok comment inbox."""
from tenant_zernio_staff_access import _writable, principal as _source_principal


def principal(cur, profile, scope):
    """Lock active roster, actor and current source; no Direct claim applies."""
    return _source_principal(cur, profile, scope.source_id, scope.account_id,
                             scope.incarnation, receiver=scope)


def can_reply(subject):
    """An authorized public-inbox reader needs a Dialogues update grant."""
    return _writable(subject)
