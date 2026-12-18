// One stage identity rule shared by the PWA shell and the React board.
(function(root){
  const labels={
    ru:{filter:'Статус BeinOne',open:'Активные',all:'Активные и закрытые',won:'Успешные',lost:'Отменённые',
      wonStage:'Успешная сделка',lostStage:'Закрыто — отменилось',fixed:'Системный финальный этап'},
    az:{filter:'BeinOne statusu',open:'Aktiv',all:'Aktiv və bağlanmış',won:'Uğurlu',lost:'Ləğv edilmiş',
      wonStage:'Uğurlu sövdələşmə',lostStage:'Bağlandı — ləğv edildi',fixed:'Sistem yekun mərhələsi'},
    en:{filter:'BeinOne status',open:'Active',all:'Active and closed',won:'Won',lost:'Cancelled',
      wonStage:'Won deal',lostStage:'Closed — cancelled',fixed:'System final stage'},
  };
  const copy=locale=>labels[locale]||labels.az;
  function finalOutcome(stage) {
    return stage?.system_final===true&&(stage.outcome==='won'||stage.outcome==='lost') ? stage.outcome : null;
  }
  function stageLabel(stage,locale) {
    const outcome=finalOutcome(stage);
    const effective=stage?.stage_name||stage?.name||'';
    return outcome&&!(stage.name_customized===true&&effective) ? copy(locale)[outcome+'Stage'] : effective;
  }
  function columnMatches(stage,mode) {
    const outcome=finalOutcome(stage);
    return mode==='all' ? !!stage : mode==='open' ? !outcome : outcome===mode;
  }
  function rowMatches(row,mode) {
    const outcome=row?.closure_outcome;
    return mode==='all' ? outcome==null||outcome==='won'||outcome==='lost' : mode==='open' ? outcome==null : outcome===mode;
  }
  function orderedStages(rows) {
    const rank=stage=>({won:1,lost:2})[finalOutcome(stage)]||0;
    return [...rows].sort((a,b)=>rank(a)-rank(b));
  }
  function orderedWorkflows(rows) {
    const pipelines=new Map();
    for(const row of rows) {
      const key=String(row.pipeline_id);
      if(!pipelines.has(key))pipelines.set(key,[]);
      pipelines.get(key).push(row);
    }
    return [...pipelines.values()].flatMap(orderedStages);
  }
  root.tenantNativeDealOutcome={copy,finalOutcome,stageLabel,columnMatches,rowMatches,orderedStages,orderedWorkflows};
})(globalThis);
