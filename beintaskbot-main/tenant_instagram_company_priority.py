"""Status-only age badges on a bounded, already-authorized Instagram page."""
from tenant_new_company_priority import settings


def status_rows(cur, profile, source, routes):
    """Return old/new and generic expiry keyed by exact thread/revision.

    Signed provider generation/peer proof has already been checked by the
    caller. Do not use a bare thread, names, or phone hints as company links.
    Multiple different known explicit companies are ambiguous, not 'new'.
    """
    config=settings(profile)
    if not config['enabled'] or not routes:
        return {}
    if len(routes)>100:
        raise ValueError('Instagram priority page too large')
    today="(CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date"
    days=config['days']
    cur.execute(f"""WITH requested AS (
      SELECT * FROM unnest(%s::text[],%s::text[]) AS p(thread,revision)
    ), material AS (
      SELECT p.thread,p.revision,r.tenant_id,r.id
      FROM requested p JOIN saas_external_dialog_routes r
        ON (r.thread_id,r.source_revision)=(p.thread,p.revision)
      WHERE r.tenant_id=%s::uuid AND r.provider='instagram' AND r.account_id=%s::uuid
    ), doc_values AS (
      SELECT m.thread,m.revision,m.tenant_id,
             COALESCE(d.company_id,t.company_id,td.company_id) AS explicit_company,
             CASE WHEN doc.kind='contact' THEN doc.id ELSE COALESCE(d.contact_id,t.contact_id,td.contact_id)
             END AS contact
      FROM material m JOIN saas_external_dialog_documents doc
        ON (doc.tenant_id,doc.route_id)=(m.tenant_id,m.id)
      LEFT JOIN saas_crm_native_deals d ON doc.kind='deal'
        AND (d.tenant_id,d.id)=(doc.tenant_id,doc.id) AND d.archived_at IS NULL
      LEFT JOIN saas_crm_native_tasks t ON doc.kind='task'
        AND (t.tenant_id,t.id)=(doc.tenant_id,doc.id) AND t.archived_at IS NULL
        AND (t.operator_company_ref IS NULL OR t.company_id IS NOT NULL)
      LEFT JOIN saas_crm_native_deals td
        ON (td.tenant_id,td.id)=(t.tenant_id,t.deal_id) AND td.archived_at IS NULL
      WHERE doc.kind IN ('task','deal','contact')
    ), explicit_set AS (
      SELECT DISTINCT thread,revision,tenant_id,explicit_company FROM doc_values WHERE explicit_company IS NOT NULL
    ), exact AS (
      SELECT thread,revision,tenant_id,explicit_company AS company_id
      FROM explicit_set es WHERE NOT EXISTS (
        SELECT 1 FROM explicit_set rival WHERE (rival.thread,rival.revision,rival.tenant_id)=(es.thread,es.revision,es.tenant_id)
          AND rival.explicit_company<>es.explicit_company
      )
    ), fallback AS (
      SELECT dv.thread,dv.revision,dv.tenant_id,members.company_id
      FROM doc_values dv JOIN saas_crm_native_contacts c ON (c.tenant_id,c.id)=(dv.tenant_id,dv.contact)
        AND c.archived_at IS NULL
      JOIN LATERAL (SELECT c.company_id WHERE c.company_id IS NOT NULL UNION
        SELECT cl.company_id FROM saas_crm_native_contact_company_links cl
        WHERE (cl.tenant_id,cl.contact_id)=(c.tenant_id,c.id)) members ON TRUE
      WHERE NOT EXISTS (
        SELECT 1 FROM explicit_set es WHERE (es.thread,es.revision,es.tenant_id)=(dv.thread,dv.revision,dv.tenant_id))
    ), companies AS (
      SELECT * FROM exact UNION SELECT * FROM fallback
    )
    SELECT c.thread,c.revision,
      CASE WHEN MAX(company.work_started_on)>{today}-{days} THEN 'new' ELSE 'old' END AS company_age,
      CASE WHEN MAX(company.work_started_on)>{today}-{days}
        THEN (MAX(company.work_started_on)+{days})::text END AS expires_on
    FROM companies c JOIN saas_crm_native_companies company
      ON (company.tenant_id,company.id)=(c.tenant_id,c.company_id)
    WHERE company.archived_at IS NULL AND company.work_started_on<={today}
    GROUP BY c.thread,c.revision""",
    ([x[0] for x in routes],[x[1] for x in routes],profile['tenant_id'],source))
    return {(row['thread'],row['revision']):row for row in cur.fetchall()}


def badges(cur,profile,source,routes):
    return {key:[{'id':'new-company-status','name':'','expires_on':row['expires_on']}]
            for key,row in status_rows(cur,profile,source,routes).items() if row['company_age']=='new'}
