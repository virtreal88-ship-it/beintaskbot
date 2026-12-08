"""One-time, owner-only note import from proven moved deals; report counts only."""
import argparse
from contextlib import contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'beintaskbot-main'))
from download_kommo_deal_notes import DownloadError, extract, host_name, positive
from tenant_crm_native_access import CRMAccessError
from tenant_crm_relation_identity import current_binding, connection_binding
from tenant_kommo import token_is_expiring
from tenant_kommo_board_provenance import digest
from tenant_kommo_notes_archive_import import import_manifest
from tenant_kommo_placed_deal_notes import proven_moved_leads
from tenant_platform_core import _fernet
from tenant_policy import TenantPolicy
from tenant_scoped_access_store import read_access_profile


@contextmanager
def database(*, read_only=False):
    # No application startup, migration or token refresh. A dry run against
    # the importer needs row locks but still always rolls back on exit.
    options='-c statement_timeout=5000 -c lock_timeout=1500'
    if read_only:
        options+=' -c default_transaction_read_only=on'
    with psycopg.connect(os.environ['DATABASE_URL'],connect_timeout=3,
                         options=options,row_factory=dict_row) as conn:
        try:
            if read_only:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            yield conn
        finally:
            conn.rollback()


def _owner(cur, tenant, actor):
    cur.execute("""SELECT 1 FROM saas_tenants t
        JOIN saas_tenant_members m ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
        WHERE t.id=%s::uuid AND t.status='active' AND t.owner_telegram_id=%s AND m.role='owner' AND m.active""",
        (tenant,actor))
    if not cur.fetchone():
        raise CRMAccessError('moved_notes_owner_required',403)
    profile=read_access_profile(cur,tenant,actor,lock=False)
    if not profile or not TenantPolicy(profile).allows_action('deals','update'):
        raise CRMAccessError('moved_notes_owner_required',403)


def _token(cur, live):
    # Read only the exact integration supplying this verified connection; do
    # not call the generic credential loader's startup migrations.
    provider=live.connection_generation.split(':',1)[0]
    cur.execute("""SELECT provider,account_domain,status,connected_at,metadata,secrets
        FROM saas_tenant_integrations WHERE tenant_id=%s::uuid AND provider=%s""",
        (live.tenant_id,provider))
    row=cur.fetchone()
    if not row or connection_binding(live.tenant_id,row)!=live or not row.get('secrets'):
        raise CRMAccessError('kommo_connection_changed',409)
    try:
        data=json.loads(_fernet().decrypt(bytes(row['secrets'])))
    except Exception:
        raise CRMAccessError('kommo_credentials_unavailable',409) from None
    if (not isinstance(data,dict) or not isinstance(data.get('access_token'),str)
            or not data['access_token'] or (provider=='kommo_manual' and (
                data.get('tenant_id')!=live.tenant_id or data.get('provider')!='kommo_manual'))):
        raise CRMAccessError('kommo_credentials_unavailable',409)
    metadata=row.get('metadata') or {}
    if provider=='kommo' and token_is_expiring(metadata.get('token_expires_at') or ''):
        raise CRMAccessError('kommo_token_expiring',409)
    return data['access_token']


def _snapshot(args, *, need_token=False):
    tenant=str(UUID(args.tenant))
    with database(read_only=True) as conn, conn.cursor() as cur:
        _owner(cur,tenant,args.actor)
        live=current_binding(cur,tenant,lock=False)
        if not live or live.account_id!=args.host:
            raise CRMAccessError('kommo_connection_changed',409)
        proofs=proven_moved_leads(cur,live,args.actor)
        token=_token(cur,live) if need_token and proofs else None
    return live,proofs,token


def signature(live,proofs):
    return digest([asdict(live),[(key,asdict(proof)) for key,proof in sorted(proofs.items())]])


def execute(args):
    live,proofs,token=_snapshot(args,need_token=args.mode!='preflight')
    fingerprint=signature(live,proofs)
    result={'status':'preflight_confirmed','eligible_deals':len(proofs),
            'older_same_account_deals':sum(p.historical_binding!=live for p in proofs.values()),
            'cohort_fingerprint':fingerprint}
    if args.mode=='preflight':
        return result
    if args.cohort!=fingerprint or not proofs:
        raise CRMAccessError('moved_notes_scope_changed',409)
    # The manifest lives strictly in the invoking Worker process, never a
    # browser, temp export, shell environment, job log or command argument.
    manifest=extract(args.host,token,args.account_id,tuple(proofs))
    del token
    ids={row['lead_id'] for row in manifest['notes']}
    if not ids<=proofs.keys():
        raise CRMAccessError('moved_notes_scope_changed',409)
    latest, latest_proofs, _=_snapshot(args)
    if signature(latest,latest_proofs)!=fingerprint:
        raise CRMAccessError('moved_notes_scope_changed',409)
    def sync(dry):
        return import_manifest(database,live.tenant_id,args.actor,args.host,args.account_id,manifest,
            dry_run=dry,expected_binding=live,expected_placed_sources=proofs)
    plan=sync(True)
    result.update(status='preview_confirmed',checked_deals=len(proofs),deals_with_text_notes=len(ids),
                  fetched_text_notes=len(manifest['notes']),preview=plan)
    if args.mode=='preview':
        return result
    if plan['skipped_unverified'] or plan['conflicts']:
        return {**result,'status':'preview_conflicts_no_write'}
    done=sync(False)
    try:
        verification=sync(True)
    except Exception:
        return {**result,'status':'import_written_verification_unconfirmed','import':done}
    if verification['would_insert'] or verification['skipped_unverified'] or verification['conflicts']:
        return {**result,'status':'import_written_verification_unconfirmed','import':done,'verification':verification}
    return {**result,'status':'import_verified','import':done,'verification':verification}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--tenant',required=True)
    p.add_argument('--actor',required=True,type=positive)
    p.add_argument('--host',required=True,type=host_name)
    p.add_argument('--account-id',type=positive)
    p.add_argument('--cohort')
    p.add_argument('--mode',choices=('preflight','preview','apply'),default='preflight')
    a=p.parse_args()
    if a.mode!='preflight' and (not a.account_id or not re.fullmatch('[a-f0-9]{64}',a.cohort or '')):
        p.error('Preview/apply require the expected Kommo account ID and latest preflight fingerprint')
    try:
        result=execute(a)
    except CRMAccessError as exc:
        result={'status':'blocked','code':exc.code}
    except DownloadError as exc:
        result={'status':'blocked_decode_or_provider','message':str(exc)}
    except Exception as exc:
        result={'status':'blocked','error_type':type(exc).__name__,'sqlstate':getattr(exc,'sqlstate',None)}
    print(json.dumps(result,separators=(',',':')))
    return 0 if result['status'] in ('preflight_confirmed','preview_confirmed','import_verified') else 2


if __name__=='__main__':
    sys.exit(main())
