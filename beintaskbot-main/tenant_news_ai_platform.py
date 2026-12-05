"""Platform-only News classification admission, before any paid provider I/O."""
import json
import os
from itertools import count
from tenant_linear_policy import TenantLinearError
from tenant_platform_model_catalog import current,enabled,revision

_TICK=count()


def credential(tenant,model):
    from tenant_ai_agent_key_policy import platform_service_ready
    from tenant_ai_spend_budget import limit_microusd,price,standard_response_fallback
    if (not enabled() or not platform_service_ready() or not limit_microusd(tenant)
            or not isinstance(model,str) or not model or model not in current()):
        return None
    key=os.environ.get('OPENAI_API_KEY')
    version=revision()
    rates=price(model) or standard_response_fallback(model)
    if not key or version is None or not rates:
        return None
    return key,version,rates


def claim(conn):
    from tenant_ai_spend_budget import _json_env,ensure_schema,reserve,limit_microusd
    from tenant_news_ai_provider import payload,OUTPUT_TOKENS
    eligible=[tenant for tenant in _json_env('AI_TENANT_SPEND_LIMITS_MICROUSD') if limit_microusd(tenant)]
    if not eligible or not current():
        return None
    # Company IDs in server settings are data, not dynamic SQL.
    from uuid import UUID
    tenants=[]
    for value in eligible:
        try:tenants.append(str(UUID(value)))
        except (ValueError,TypeError):continue
    if not tenants:
        return None
    tenants.sort()
    offset=next(_TICK)%len(tenants)
    tenants=tenants[offset:]+tenants[:offset]
    ensure_schema(conn)
    with conn.cursor() as cur:
        cur.execute("""UPDATE saas_news_ai_runs SET status='unknown',updated_at=now()
          WHERE status='sending' AND updated_at<now()-interval '5 minutes'""")
        cur.execute("""SELECT n.* FROM saas_linear_news n JOIN saas_tenants t ON t.id=n.tenant_id
          JOIN saas_tenant_members m ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
          JOIN saas_tenant_integrations i ON i.tenant_id=n.tenant_id AND i.provider='news_ai'
          WHERE n.tenant_id=ANY(%s::uuid[]) AND n.status='pending'
            AND n.created_at>=now()-interval '90 days' AND t.status='active'
            AND m.active=TRUE AND m.role='owner' AND n.source->'manual' IS DISTINCT FROM 'true'::jsonb
            AND i.metadata->'enabled'='true'::jsonb AND i.metadata->'consent'='true'::jsonb
            AND i.metadata->>'model'=ANY(%s::text[])
            AND NOT EXISTS(SELECT 1 FROM saas_news_ai_runs r WHERE r.tenant_id=n.tenant_id AND r.news_id=n.id)
          ORDER BY array_position(%s::uuid[],n.tenant_id),n.created_at,n.id LIMIT 8
          FOR UPDATE OF n SKIP LOCKED""",(tenants,list(current()),tenants))
        for item in cur.fetchall():
            tenant=str(item['tenant_id'])
            cur.execute("""SELECT metadata,updated_at FROM saas_tenant_integrations
                WHERE tenant_id=%s::uuid AND provider='news_ai' FOR SHARE""",(tenant,))
            connection=cur.fetchone()
            config=(connection or {}).get('metadata') or {}
            model=config.get('model')
            if config.get('enabled') is not True or config.get('consent') is not True:
                continue
            credentials=credential(tenant,model)
            if not credentials:
                continue
            key,version,rates=credentials
            call_key='platform-news:'+str(item['id'])
            cur.execute("""SELECT 1 FROM saas_ai_spend_reservations
                WHERE tenant_id=%s::uuid AND call_key=%s""",(tenant,call_key))
            if cur.fetchone():
                continue
            # Conservative byte upper bound on this fixed provider payload; no tools or media.
            body=payload(model,item['title'],item['summary'],service_tier='default')
            input_upper=len(json.dumps(body).encode())+4096
            try:
                reservation=reserve(cur,tenant,call_key,'news_classify',model,input_upper,OUTPUT_TOKENS,
                                    track_uncapped=True,_bounded_prices=rates)
            except TenantLinearError as error:
                if str(error) not in {'ai_spend_budget_exhausted','ai_spend_limit_unavailable','ai_spend_price_unknown'}:
                    raise
                continue
            if not reservation:
                continue
            cur.execute("""INSERT INTO saas_news_ai_runs(tenant_id,news_id,status,source_version,config_version)
              VALUES(%s::uuid,%s::uuid,'sending',%s,%s) RETURNING news_id""",
              (tenant,item['id'],item['updated_at'],str(connection['updated_at'])))
            result={**item,'tenant_id':tenant,'api_key':key,'model':model,'config_version':str(connection['updated_at']),
                    'call_key':call_key,'catalog_version':version,'bounded_prices':rates}
            conn.commit()
            return result
    conn.commit()
    return None


def before_dispatch(conn,item):
    with conn.cursor() as cur:
        cur.execute("""SELECT n.updated_at,n.status,i.metadata,i.updated_at AS config_at
          FROM saas_linear_news n JOIN saas_tenants t ON t.id=n.tenant_id
          JOIN saas_tenant_members m ON m.tenant_id=t.id AND m.telegram_id=t.owner_telegram_id
          JOIN saas_tenant_integrations i ON i.tenant_id=n.tenant_id AND i.provider='news_ai'
          JOIN saas_news_ai_runs r ON r.tenant_id=n.tenant_id AND r.news_id=n.id
          WHERE n.tenant_id=%s::uuid AND n.id=%s::uuid AND t.status='active' AND m.active=TRUE
            AND m.role='owner' AND r.status='sending' FOR SHARE OF n,t,m,i,r""",
          (item['tenant_id'],item['id']))
        row=cur.fetchone()
        return bool(row and row['status']=='pending' and row['updated_at']==item['updated_at']
            and str(row['config_at'])==item['config_version']
            and row['metadata'].get('enabled') is True and row['metadata'].get('consent') is True
            and row['metadata'].get('model')==item['model']
            and credential(item['tenant_id'],item['model'])==(item['api_key'],item['catalog_version'],item['bounded_prices']))
