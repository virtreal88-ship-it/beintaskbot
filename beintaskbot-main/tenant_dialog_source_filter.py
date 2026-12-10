"""Fixed vocabulary for CRM dialogue presentation, not a source access grant."""
from tenant_linear_policy import TenantLinearError

DIALOG_SOURCES = ('connect', 'tiktok', 'instagram', 'operator_widget', 'kommo')


def validate_dialog_sources(value):
    if (not isinstance(value, (list, tuple)) or len(value) > len(DIALOG_SOURCES)
            or any(not isinstance(source, str) or source not in DIALOG_SOURCES for source in value)):
        raise TenantLinearError('Некорректные источники диалогов.', 400)
    return [source for source in DIALOG_SOURCES if source in value]
