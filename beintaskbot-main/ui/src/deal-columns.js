// Metadata comes from the authenticated, pipeline-scoped server catalog.
import {stageStyle} from './deal-stage-style.js';
export const stageKey = (pipeline, stage) => `${pipeline}:${stage}`;
export function dealColumns(rows, catalog = [], hidden = []) {
  const result = new Map();
  for (const p of catalog) for (const [index, s] of (p.stages || []).entries()) {
    const key = stageKey(p.pipeline_id, s.stage_id);
    result.set(key, {key, pipeline: p.name || `#${p.pipeline_id}`, name: s.name || `#${s.stage_id}`,
      pipelineRecord:p, stageRecord:s, appearance: stageStyle(s.color, index), rows: []});
  }
  for (const row of rows) {
    const key = stageKey(row.pipeline_id, row.status_id);
    // Own-created deals may be outside the assigned pipeline catalog. Do not
    // infer that pipeline's other stages from a single authorized deal.
    if (!result.has(key)) result.set(key, {key, pipeline: row.pipeline_name || `#${row.pipeline_id}`, name: row.stage_name || `#${row.status_id}`, appearance: stageStyle(row.stage_color, Number(row.status_id) || 0), rows: []});
    result.get(key).rows.push(row);
  }
  const excluded = new Set(hidden);
  return [...result.values()].filter(column => !excluded.has(column.key));
}

export function visibleDealColumns(rows, catalog, hidden, combined) {
  if (!combined) return dealColumns(rows, catalog, hidden);
  const excluded = new Set(hidden);
  // A unified stage has one checkbox (its Kommo key). Apply it to the
  // entire visual column, not just the Kommo half of the column.
  return coalesceDealColumns(dealColumns(rows, catalog)).filter(column =>
    !(column.aliases || [column]).some(alias => excluded.has(alias.key)));
}

const sameLabel = text => typeof text === 'string'
  ? text.normalize('NFKC').trim().replace(/\s+/gu,' ').toLowerCase().replace(/\u0307/gu,'') : '';

// Merge presentation only. Catalog IDs and source-specific stage permissions
// remain distinct. Ambiguous duplicates inside one source are not aliases.
export function coalesceDealColumns(columns) {
  const labels=new Map();
  for(const column of columns){
    if(column.pipelineRecord?.original_pipeline_id&&column.stageRecord?.system_final===true)continue;
    const pipeline=sameLabel(column.pipelineRecord?.name), stage=sameLabel(column.stageRecord?.name);
    if(!pipeline||!stage)continue;
    const key=JSON.stringify([pipeline,stage]);
    if(!labels.has(key))labels.set(key,[]);
    labels.get(key).push(column);
  }
  const merged=new Map(),replaced=new Set();
  for(const peers of labels.values()){
    if(peers.length!==2||Boolean(peers[0].pipelineRecord.original_pipeline_id)===Boolean(peers[1].pipelineRecord.original_pipeline_id))continue;
    merged.set(peers[0],{...peers[0],aliases:peers,rows:peers.flatMap(column=>column.rows)});
    replaced.add(peers[1]);
  }
  return columns.filter(column=>!replaced.has(column)).map(column=>merged.get(column)||column);
}

// Combine settings only for a uniquely matched pair of source pipelines.
// Exact source keys remain attached so one checkbox can save both preferences.
export function dealSettingsGroups(catalog) {
  const byLabel=new Map(), pairs=new Map(), secondary=new Set();
  for(const pipeline of catalog){
    const label=sameLabel(pipeline.name);
    if(!label)continue;
    if(!byLabel.has(label))byLabel.set(label,[]);
    byLabel.get(label).push(pipeline);
  }
  for(const peers of byLabel.values()){
    if(peers.length!==2||Boolean(peers[0].original_pipeline_id)===Boolean(peers[1].original_pipeline_id))continue;
    const [first,second]=peers[0].can_manage_columns!==true&&peers[1].can_manage_columns===true
      ? [peers[1],peers[0]] : peers;
    pairs.set(first,second);secondary.add(second);
  }
  return catalog.filter(p=>!secondary.has(p)).map(pipeline=>{
    const peer=pairs.get(pipeline);
    const entries=dealColumns([],peer?[pipeline,peer]:[pipeline]);
    return {pipeline,pipelines:peer?[pipeline,peer]:[pipeline],entries:peer?coalesceDealColumns(entries):entries};
  });
}

export function dealDropStage(row, column, permitted) {
  if(!row||!column)return null;
  for(const entry of column.aliases||[column]){
    const pipeline=entry.pipelineRecord?.pipeline_id, stage=entry.stageRecord?.stage_id;
    if(stage!=null&&String(pipeline)===String(row.pipeline_id)&&permitted.some(target=>
      String(target.pipeline_id)===String(pipeline)&&String(target.stage_id)===String(stage)))return stage;
  }
  return null;
}
