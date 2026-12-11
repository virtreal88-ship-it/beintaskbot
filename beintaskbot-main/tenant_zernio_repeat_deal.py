"""Native deal action for a generation-bound automatic TikTok step."""
from tenant_crm_native_access import CRMAccessError
from tenant_linear_policy import TenantLinearError
from tenant_zernio_dialog_read import _rev
from tenant_zernio_direct_fresh_guard import _latest


def linked_deal(cur, scope, thread, expected_inbound):
    inbound=_latest(cur,scope,thread)
    if not inbound or inbound['platform_message_id']!=expected_inbound:
        return None
    cur.execute("""SELECT DISTINCT d.id::text AS id,d.pipeline_id,d.stage_id,d.updated_at
      FROM saas_external_dialog_routes r JOIN saas_external_dialog_documents l
        ON (l.tenant_id,l.route_id)=(r.tenant_id,r.id) AND l.kind='deal'
      JOIN saas_crm_native_deals d ON (d.tenant_id,d.id)=(l.tenant_id,l.id)
      WHERE r.tenant_id=%s AND r.provider='tiktok' AND r.account_id=%s AND r.thread_id=%s
      AND r.peer_id=%s AND r.source_revision=%s AND d.archived_at IS NULL
      ORDER BY id LIMIT 2""",
      (scope.tenant_id,scope.source_id,thread,inbound['participant_id'],
       _rev((*scope.scope[:2],scope.account_id),scope.incarnation,thread)))
    rows=cur.fetchall()
    if len(rows)!=1:
        return None
    return {**rows[0],'updated_at':rows[0]['updated_at'].isoformat()}


def move(cur, scope, row, baseline, current, stage):
    if not baseline or baseline!=current:
        return 'no_unique_or_unchanged_linked_deal',current
    from tenant_crm_native_deals import move_deal_stage
    try:
        changed=move_deal_stage(scope.tenant_id,current['id'],stage,
            expected_updated_at=current['updated_at'],actor_id=row['actor_id'],
            connection=cur.connection,pipeline_id=current['pipeline_id'],local_only=True)
    except (ValueError,CRMAccessError,TenantLinearError) as exc:
        if isinstance(exc,(CRMAccessError,TenantLinearError)) and exc.status>=500:
            raise
        return 'stage_or_access_unavailable',current
    if not changed:
        return 'stage_or_access_unavailable',current
    return 'stage_changed', {**current,'stage_id':changed['stage_id'],
                             'updated_at':changed['updated_at'].isoformat()}
