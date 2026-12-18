"""Typed terminal stages for native deal pipelines, never inferred from labels."""
import json

LABELS={'lost':'Закрыто — отменилось','won':'Успешная сделка'}
OUTCOMES=('open','all','won','lost')


def stage_metadata(outcome, name):
    if outcome not in LABELS:
        return {}
    default = LABELS[outcome]
    return {'system_final': True, 'outcome': outcome, 'default_name': default,
            'name_customized': name != default}


def authorize(cur,tenant,ident,pipeline,stage):
    """Transaction-local exact destination; only the explicit deal-card API calls it."""
    cur.execute("""SELECT set_config('beinone.explicit_native_terminal',
      jsonb_build_array(%s::text,%s::text,%s::text,%s::text)::text, true)""",
      (str(tenant),str(ident),pipeline,stage))


def authorize_rename(cur, tenant, pipeline, stage, name):
    cur.execute("""SELECT set_config('beinone.explicit_terminal_rename',
      jsonb_build_array(%s::text,%s::text,%s::text,%s::text)::text, true)""",
      (str(tenant), pipeline, stage, name))


def authorize_color(cur, tenant, pipeline, stage, color):
    cur.execute("""SELECT set_config('beinone.explicit_terminal_color',
      jsonb_build_array(%s::text,%s::text,%s::text,%s::text)::text, true)""",
      (str(tenant), pipeline, stage, color))


def migrate(cur):
    cur.execute("""ALTER TABLE saas_tenant_pipeline_stages ADD COLUMN IF NOT EXISTS system_final_outcome TEXT
        CHECK(system_final_outcome IN ('won','lost') AND system_final_outcome=stage_type)""")
    cur.execute("""CREATE UNIQUE INDEX IF NOT EXISTS saas_native_stage_one_final
        ON saas_tenant_pipeline_stages(tenant_id,pipeline_id,system_final_outcome)
        WHERE system_final_outcome IS NOT NULL""")
    cur.execute("""ALTER TABLE saas_crm_native_deals
        ADD COLUMN IF NOT EXISTS closure_outcome TEXT CHECK(closure_outcome IN ('won','lost')),
        ADD COLUMN IF NOT EXISTS closed_at TIMESTAMPTZ
          CHECK ((closed_at IS NULL)=(closure_outcome IS NULL))""")
    cur.execute("""CREATE INDEX IF NOT EXISTS saas_native_deal_closure_query
        ON saas_crm_native_deals(tenant_id,pipeline_id,closure_outcome,closed_at)
        WHERE closure_outcome IS NOT NULL AND archived_at IS NULL""")
    cur.execute("""CREATE OR REPLACE FUNCTION beinone_is_native_pipeline(pid text, settings jsonb)
        RETURNS boolean IMMUTABLE LANGUAGE SQL AS $$
        SELECT COALESCE(settings->>'provider','') IN ('beintaskbot','native')
          OR (COALESCE(settings->>'provider','')='' AND pid !~ '^[1-9][0-9]*$') $$""")
    cur.execute("""CREATE OR REPLACE FUNCTION beinone_keep_native_terminal_stages()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP IN ('UPDATE','DELETE') AND OLD.system_final_outcome IS NOT NULL THEN
            IF TG_OP='DELETE' AND NOT EXISTS (SELECT 1 FROM saas_tenant_pipelines p
                WHERE p.tenant_id=OLD.tenant_id AND p.pipeline_id=OLD.pipeline_id) THEN
              RETURN OLD; -- parent pipeline/tenant cascade, not stage API deletion
            END IF;
            IF TG_OP='UPDATE' AND (
                NEW IS NOT DISTINCT FROM OLD OR (
                  (to_jsonb(NEW)-'name'-'updated_at')=(to_jsonb(OLD)-'name'-'updated_at')
                  AND NEW.updated_at=transaction_timestamp()
                  AND COALESCE(current_setting('beinone.explicit_terminal_rename',true),'')=
                    jsonb_build_array(NEW.tenant_id::text,NEW.pipeline_id,NEW.stage_id,NEW.name)::text
                  AND NEW.name=btrim(NEW.name) AND char_length(NEW.name) BETWEEN 1 AND 180
                  AND lower(NEW.name) NOT IN ('неразобранное','unsorted')
                ) OR (
                  (to_jsonb(NEW)-'settings'-'updated_at')=(to_jsonb(OLD)-'settings'-'updated_at')
                  AND (NEW.settings-'color')=(OLD.settings-'color')
                  AND NEW.updated_at=transaction_timestamp()
                  AND (NOT (NEW.settings ? 'color') OR (
                        jsonb_typeof(NEW.settings->'color')='string' AND NEW.settings->>'color' ~ '^#[a-f0-9]{6}$'))
                  AND COALESCE(current_setting('beinone.explicit_terminal_color',true),'')=
                    jsonb_build_array(NEW.tenant_id::text,NEW.pipeline_id,NEW.stage_id,NEW.settings->>'color')::text
                )
            ) THEN
              RETURN NEW;
            END IF;
            RAISE EXCEPTION 'native_system_final_stage' USING ERRCODE='23514';
          END IF;
          IF TG_OP='DELETE' THEN RETURN OLD; END IF;
          IF NEW.system_final_outcome IS NOT NULL AND (TG_OP='UPDATE' OR NOT EXISTS (
            SELECT 1 FROM saas_tenant_pipelines p WHERE p.tenant_id=NEW.tenant_id
              AND p.pipeline_id=NEW.pipeline_id AND beinone_is_native_pipeline(p.pipeline_id,p.settings)
          )) THEN
            RAISE EXCEPTION 'native_system_final_stage' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$""")
    cur.execute("""CREATE OR REPLACE TRIGGER beinone_keep_native_terminal_stages BEFORE INSERT OR UPDATE OR DELETE
        ON saas_tenant_pipeline_stages FOR EACH ROW EXECUTE FUNCTION beinone_keep_native_terminal_stages()""")
    # No IDs reserved in advance: arbitrary historical/custom IDs may already
    # exist. The partial DB unique index owns concurrency and stable identity.
    labels=json.dumps(LABELS,ensure_ascii=True).replace("'","''")
    cur.execute(f"""CREATE OR REPLACE FUNCTION beinone_provision_native_terminal_stages()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP='INSERT' AND NEW.settings->>'provider' IN ('beintaskbot','native') THEN
            INSERT INTO saas_tenant_pipeline_stages(tenant_id,pipeline_id,stage_id,name,sort_order,stage_type,system_final_outcome)
              SELECT NEW.tenant_id,NEW.pipeline_id,'system-final-'||f.key||'-'||gen_random_uuid()::text,
                f.value,CASE f.key WHEN 'won' THEN 1000000000 ELSE 1000000001 END,f.key,f.key
              FROM jsonb_each_text('{labels}'::jsonb) f
              ON CONFLICT DO NOTHING;
          ELSIF TG_OP='UPDATE' AND NOT beinone_is_native_pipeline(NEW.pipeline_id,NEW.settings) AND EXISTS(SELECT 1 FROM saas_tenant_pipeline_stages s
              WHERE s.tenant_id=NEW.tenant_id AND s.pipeline_id=NEW.pipeline_id AND s.system_final_outcome IS NOT NULL) THEN
            RAISE EXCEPTION 'native_pipeline_provider_locked' USING ERRCODE='23514';
          END IF;
          RETURN NEW;
        END $$""")
    cur.execute("""CREATE OR REPLACE TRIGGER beinone_provision_native_terminal_stages AFTER INSERT OR UPDATE OF settings
        ON saas_tenant_pipelines FOR EACH ROW EXECUTE FUNCTION beinone_provision_native_terminal_stages()""")
    cur.execute("""CREATE OR REPLACE FUNCTION beinone_set_native_deal_closure()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE picked text;
        BEGIN
          SELECT s.system_final_outcome INTO picked FROM saas_tenant_pipeline_stages s
            WHERE s.tenant_id=NEW.tenant_id AND s.pipeline_id=NEW.pipeline_id AND s.stage_id=NEW.stage_id;
          IF ((TG_OP='INSERT' AND picked IS NOT NULL)
              OR (TG_OP='UPDATE' AND (picked IS NOT NULL OR OLD.closure_outcome IS NOT NULL)
                  AND (NEW.tenant_id,NEW.pipeline_id,NEW.stage_id) IS DISTINCT FROM
                      (OLD.tenant_id,OLD.pipeline_id,OLD.stage_id)))
            AND COALESCE(current_setting('beinone.explicit_native_terminal',true),'') <>
                jsonb_build_array(NEW.tenant_id::text,NEW.id::text,NEW.pipeline_id,NEW.stage_id)::text THEN
              RAISE EXCEPTION 'native_terminal_requires_explicit_card_move' USING ERRCODE='23514';
          END IF;
          NEW.closure_outcome := picked;
          IF picked IS NULL THEN NEW.closed_at := NULL;
          ELSIF TG_OP='UPDATE' AND OLD.closure_outcome=picked AND OLD.closed_at IS NOT NULL THEN
            NEW.closed_at := OLD.closed_at;
          ELSE NEW.closed_at := clock_timestamp();
          END IF;
          RETURN NEW;
        END $$""")
    cur.execute("""CREATE OR REPLACE TRIGGER beinone_set_native_deal_closure
        BEFORE INSERT OR UPDATE OF tenant_id,pipeline_id,stage_id,closure_outcome,closed_at
        ON saas_crm_native_deals FOR EACH ROW EXECUTE FUNCTION beinone_set_native_deal_closure()""")
