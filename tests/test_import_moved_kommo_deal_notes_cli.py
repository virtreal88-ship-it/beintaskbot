"""Command safety contracts; synthetic credentials and manifests only."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

SCRIPTS=Path(__file__).resolve().parents[1]/'scripts'
sys.path.insert(0,str(SCRIPTS))
try:
    spec=importlib.util.spec_from_file_location('moved_kommo_cli_test',SCRIPTS/'import_moved_kommo_deal_notes.py')
    cli=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
finally:
    sys.path.remove(str(SCRIPTS))

from tenant_crm_relation_contract import ProviderBinding
from tenant_kommo_placed_deal_notes import MovedDealProof

TENANT='aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'
HOST='fixture.kommo.com'
LIVE=ProviderBinding(TENANT,'kommo',HOST,'kommo_manual:new-generation')
OLD=ProviderBinding(TENANT,'kommo',HOST,'kommo_manual:old-generation')
PROOFS={31:MovedDealProof(OLD,'fixture-proof','fixture-pipeline','fixture-stage','fixture-revision')}
TEST_NOTE='Synthetic text never printed'
TEST_TOKEN='Synthetic auth never printed'


def args(mode, fingerprint=None):
    return SimpleNamespace(tenant=TENANT,actor=1,host=HOST,account_id=2,mode=mode,cohort=fingerprint)


def test_preflight_no_token_or_provider_and_apply_rejects_stale_before_fetch(monkeypatch):
    calls=[]
    def snapshot(_args, *, need_token=False):
        calls.append(need_token)
        return LIVE,PROOFS,TEST_TOKEN if need_token else None
    monkeypatch.setattr(cli,'_snapshot',snapshot)
    def no_fetch(*_args):
        raise AssertionError('Unexpected provider call')
    monkeypatch.setattr(cli,'extract',no_fetch)
    preflight=cli.execute(args('preflight'))
    assert calls==[False]
    assert preflight['eligible_deals']==preflight['older_same_account_deals']==1
    assert 'cohort_fingerprint' in preflight
    with pytest.raises(cli.CRMAccessError,match='moved_notes_scope_changed'):
        cli.execute(args('apply','0'*64))


def test_apply_extracts_only_selected_proofs_and_returns_counts(monkeypatch):
    def snapshot(_args, *, need_token=False):
        return LIVE,PROOFS,TEST_TOKEN if need_token else None
    monkeypatch.setattr(cli,'_snapshot',snapshot)
    def extract(host, token, account_id, ids):
        assert (host,token,account_id,ids)==(HOST,TEST_TOKEN,2,(31,))
        return {'account_id':2,'account_domain':HOST,'notes':[{'lead_id':31,'note_id':7,'text':TEST_NOTE}]}
    monkeypatch.setattr(cli,'extract',extract)
    sequence=[]
    def importer(connection, tenant, actor, host, account_id, manifest, *, dry_run, expected_binding, expected_placed_sources):
        sequence.append(dry_run)
        assert (tenant,actor,host,account_id)==(TENANT,1,HOST,2)
        assert expected_binding==LIVE and expected_placed_sources==PROOFS
        assert manifest['notes'][0]['text']==TEST_NOTE
        return {'skipped_unverified':0,'conflicts':0,'preserved_local_override':0,'already_saved':int(len(sequence)>1),
                ('would_insert' if dry_run else 'inserted'):int(len(sequence)<3)}
    monkeypatch.setattr(cli,'import_manifest',importer)
    result=cli.execute(args('apply',cli.signature(LIVE,PROOFS)))
    assert result['status']=='import_verified'
    assert sequence==[True,False,True]
    assert result['fetched_text_notes']==result['checked_deals']==1
    assert TEST_TOKEN not in json.dumps(result)
    assert TEST_NOTE not in json.dumps(result)
