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


def external_link_company_status_sql(*, tenant_sql, channel_sql, exact_thread_sql, provider, days):
    """Build an internal lateral query for a source's already-authorized route.

    The caller supplies a provider-authenticated generation-qualified thread key.
    Only age and the opaque badge cutoff are returned. Never use a display name,
    phone, or a bare external thread key to infer a contact.
    """
    from tenant_new_company_priority import MAX_DAYS

    if provider not in {'tiktok', 'instagram'} or type(days) is not int or not 1 <= days <= MAX_DAYS:
        raise ValueError('Invalid external company status projection')
    today = "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date"
    return f"""SELECT
        CASE WHEN MAX(company.work_started_on) > {today} - {days} THEN 'new'
             WHEN MAX(company.work_started_on) IS NOT NULL THEN 'old' END AS company_age,
        CASE WHEN MAX(company.work_started_on) > {today} - {days}
             THEN (MAX(company.work_started_on) + {days})::text END AS badge_expires_on
      FROM saas_crm_native_contact_conversations edge
      JOIN saas_crm_native_contacts contact
        ON (contact.tenant_id,contact.id)=(edge.tenant_id,edge.contact_id)
        AND contact.archived_at IS NULL
      JOIN LATERAL (
        SELECT contact.company_id AS id WHERE contact.company_id IS NOT NULL
        UNION
        SELECT member.company_id FROM saas_crm_native_contact_company_links member
          WHERE (member.tenant_id,member.contact_id)=(edge.tenant_id,contact.id)
      ) eligible ON TRUE
      JOIN saas_crm_native_companies company ON (company.tenant_id,company.id)=(edge.tenant_id,eligible.id)
        AND company.archived_at IS NULL AND company.work_started_on <= {today}
      WHERE edge.tenant_id={tenant_sql} AND edge.channel_id={channel_sql}
        AND edge.provider='{provider}' AND edge.conversation_id={exact_thread_sql}"""
