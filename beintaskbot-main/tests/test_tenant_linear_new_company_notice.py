import asyncio
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4


from test_crm_native_companies import company_db
from test_new_company_priority import _configure, _today
from test_tenant_support_inbox import A, B, database, db
from tenant_beinsystems_operator_access import PROVIDER
from tenant_crm_native_companies import create_company
from tenant_new_company_activity_store import TENANT_ENV
from tenant_proactive_risk_policy import linear_scope
import tenant_proactive_risk_schema as risk_schema
import tenant_linear_new_company_notice as notice
import tenant_linear_observer as observer
import tenant_linear_observer_schema as observer_schema
import tenant_platform_core
import tenant_telegram_binding


def test_exact_linear_creation_to_verified_private_telegram(company_db, monkeypatch):
    monkeypatch.setenv(TENANT_ENV, A)
    monkeypatch.setattr(tenant_platform_core, '_connect', lambda: company_db)
    monkeypatch.setattr(observer_schema, '_ready', False)
    observer_schema.ensure_observer_schema(company_db)
    monkeypatch.setattr(risk_schema, '_ready', False)
    risk_schema.ensure_schema(company_db)
    query = company_db.query

    def typed_query(sql, args=()):
        rows = query(sql, args)
        if sql.startswith('SELECT state_id,source_version,source_scope,snapshot FROM saas_linear_snapshots'):
            for row in rows:
                row['source_version'] = datetime.fromisoformat(row['source_version'])
        return rows

    monkeypatch.setattr(company_db, 'query', typed_query)
    _configure(company_db,A,[])
    today = _today(company_db)
    new = create_company(A,'Synthetic New',work_started_on=(today-timedelta(days=1)).isoformat())
    old = create_company(A,'Synthetic Old',work_started_on=(today-timedelta(days=30)).isoformat())
    missing = create_company(A,'Synthetic no date')
    now = datetime.now(timezone.utc)
    instance, stale_instance, team = (str(uuid4()) for _ in range(3))
    rules = {'workflow':{'enabled':True,'sync_enabled':True,'account_prefix':'Account'},'team_id':team}
    with company_db.cursor() as cur:
        tenant_telegram_binding._schema(cur)
        cur.execute("""UPDATE saas_tenants SET modules=modules||'{"linear":true}'::jsonb WHERE id=%s""",(A,))
        cur.execute("""INSERT INTO saas_tenant_integrations(tenant_id,provider,status,metadata,updated_at)
          VALUES(%s,'linear','connected',%s::jsonb,%s),(%s,%s,'connected',%s::jsonb,%s)""",
          (A,json.dumps({'settings':rules}),now,A,PROVIDER,json.dumps({'connection_instance_id':instance,'generation':'current'}),now))
        for account, company, generation, connection in (
            ('new-login',new,'current',instance),('old-login',old,'current',instance),
            ('no-date',missing,'current',instance),('stale-login',new,'old',stale_instance),
        ):
            cur.execute("""INSERT INTO saas_beinsystems_operator_links
                (id,tenant_id,connection_generation,connection_instance_id,local_entity_type,local_entity_id,
                 external_entity_type,external_id,verification_basis,evidence_summary,verified_by)
                VALUES(%s,%s,%s,%s,'company',%s,'account',%s,'manual','Synthetic',11)""",
                 (str(uuid4()),A,generation,connection,company['id'],account))
        cur.execute("INSERT INTO saas_tenant_telegram_bindings(tenant_id,actor_id,chat_id) VALUES(%s,11,41001),(%s,22,42001)", (A,B))
    company_db.commit()
    scope=linear_scope(now,team)

    def issue(desc='Account: NEW-LOGIN', *, drift=0):
        return {'id':str(uuid4()),'team':{'id':team},'createdAt':(now-timedelta(seconds=5+drift)).isoformat(),
                'updatedAt':(now-timedelta(seconds=2)).isoformat(),'description':desc,
                'identifier':'BS-101','title':'Synthetic task','url':'https://linear.app/org/issue/BS-101/synthetic'}
    def observe(payload, *, historical=False):
        with company_db.cursor() as cur:
            observer.store_issue(cur,A,rules,payload,baseline=historical,source_scope=scope,source_checked_at=now,
                                 creation_since=now-timedelta(minutes=1))
        company_db.commit()
    for desc in ('Account: old-login','Account: no-date','Account: stale-login','Account: nonexistent',
                 'Account: new-login-suffix','Account: new-login\nAccount: old-login','text only'):
        observe(issue(desc))
    observe(issue(drift=3600))
    observed_without_account=issue('body only')
    observe(observed_without_account)
    observe({**observed_without_account,'description':'Account: new-login','updatedAt':now.isoformat()})
    observe(issue(),historical=True)
    accepted=issue()
    observe(accepted)
    observe({**accepted, 'state': {'id':'handoff'},'updatedAt':now.isoformat()})
    assert notice.claim(B) is None
    bot=SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(message_id=741)))
    asyncio.run(notice.deliver(bot))
    assert bot.send_message.await_count == 1
    sent=bot.send_message.await_args.kwargs
    assert sent['chat_id']==41001 and 'BS-101' in sent['text']
    assert 'new-login' not in sent['text'] and 'linear.app/org/issue/BS-101/' in sent['text']
    asyncio.run(notice.deliver(bot))
    assert bot.send_message.await_count == 1

    lost_binding = issue()
    observe(lost_binding)
    with company_db.cursor() as cur:
        cur.execute("UPDATE saas_tenant_telegram_bindings SET revoked_at=now() WHERE tenant_id=%s",(A,))
    company_db.commit()
    asyncio.run(notice.deliver(bot))
    assert bot.send_message.await_count == 1
    with company_db.cursor() as cur:
        cur.execute("SELECT issue_id::text,status,message_id FROM saas_linear_new_company_notices")
        assert {row['issue_id']:(row['status'],row['message_id']) for row in cur.fetchall()} == {
            accepted['id']:('delivered',741),lost_binding['id']:('skipped',None)}


def test_untrusted_issue_url_cannot_be_published_in_telegram():
    assert notice._text({'url':'https://linear.app.example.invalid/issue/hi'}).endswith(notice._FALLBACK)
