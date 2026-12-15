"""Company-age filter contract shared by dialogue source adapters."""
from datetime import timedelta

COMPANY_AGES = frozenset(('all', 'new', 'old'))


def validate_company_age(value):
    if not isinstance(value, str) or value not in COMPANY_AGES:
        raise ValueError('Invalid dialogue company status')
    return value


def classify_company_dates(dates, *, today, days):
    """Dates come only from canonically linked, tenant-scoped active companies."""
    cutoff = today - timedelta(days=days)
    old = False
    for started in dates:
        if started is None or started > today:
            continue
        if started > cutoff:
            return 'new'
        old = True
    return 'old' if old else None
