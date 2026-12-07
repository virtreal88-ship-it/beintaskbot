const stageCopy={
  en:{refresh:'Sync and refresh the deal before moving it.',storage:'Command storage unavailable.',saved:'Command could not be saved.',previous:'Check the previous stage move before sending another.',unknown:'Result unknown. Repeat the same move to check; do not create another request.',receipt:'Stage move receipt is invalid. Check the same request.',denied:'This stage is outside your assigned funnel.',changed:'The deal changed. Refresh the list before moving it.',billing:'Kommo declined the stage change. Renew the Kommo subscription to make changes.'},
  ru:{refresh:'Синхронизируйте и обновите сделку перед переносом.',storage:'Хранилище запроса недоступно.',saved:'Не удалось сохранить запрос.',previous:'Сначала проверьте предыдущий перенос.',unknown:'Результат пока неизвестен. Повторите тот же перенос для проверки, новый запрос не отправится.',receipt:'Ответ о переносе не подтверждён. Проверьте тот же запрос.',denied:'Этот этап вне назначенной вам воронки.',changed:'Сделка изменилась. Обновите список перед переносом.',billing:'Kommo отклонил смену этапа. Для изменений продлите подписку Kommo.'},
  az:{refresh:'Daşımadan əvvəl sövdələşməni sinxronlaşdırıb yeniləyin.',storage:'Sorğu yaddaşı əlçatan deyil.',saved:'Sorğunu yadda saxlamaq olmadı.',previous:'Əvvəlki yerdəyişmənin nəticəsini yoxlayın.',unknown:'Nəticə hələ məlum deyil. Yoxlama üçün eyni mərhələyə yenidən daşıyın; yeni sorğu göndərilməyəcək.',receipt:'Yerdəyişmə cavabı təsdiqlənmədi. Eyni sorğunu yoxlayın.',denied:'Bu mərhələ sizə təyin edilmiş vərəqə aid deyil.',changed:'Sövdələşmə dəyişib. Daşımadan əvvəl siyahını yeniləyin.',billing:'Kommo mərhələ dəyişikliyini rədd etdi. Dəyişiklik etmək üçün Kommo abunəliyini yeniləyin.'}
};
const message=key=>(stageCopy[globalThis.document?.documentElement?.lang]||stageCopy.en)[key];
// Persist the immutable command before send. An uncertain request is only
// verified under its original ID; never manufacture a retry PATCH.
export function canIdentifyKommoDeal(row){return /^[a-f0-9]{64}$/.test(row.source_revision||'')&&['kommo_lead_id','pipeline_id','status_id'].every(key=>typeof row[key]==='number'?Number.isSafeInteger(row[key])&&row[key]>0:/^[1-9][0-9]{0,18}$/.test(String(row[key])));}
export function hasPendingKommoDealMove(row,target,context,targetPipeline=row.pipeline_id){
  try{const saved=JSON.parse(sessionStorage.getItem(`kommo-stage:${context.tenant_id}:${context.user_id}:${row.kommo_lead_id}`)||'null');return !!saved&&String(saved.stage_id)===String(target)&&String(saved.target_pipeline_id||saved.expected_pipeline_id)===String(targetPipeline);}catch{return false;}
}
export async function verifyKommoDealMove(row,target,context,targetPipeline=row.pipeline_id){
  return moveKommoDeal(row,target,context,targetPipeline,true);
}
export async function moveKommoDeal(row, target, context, targetPipeline=row.pipeline_id, verifyOnly=false) {
  if(!canIdentifyKommoDeal(row))throw Error(message('refresh'));
  const key=`kommo-stage:${context.tenant_id}:${context.user_id}:${row.kommo_lead_id}`;
  const expected=Number(row.raw?.updated_at)||Math.floor(Date.parse(row.source_updated_at)/1000);
  const payload={source_revision:row.source_revision,lead_id:String(row.kommo_lead_id),expected_pipeline_id:String(row.pipeline_id),expected_status_id:String(row.status_id),expected_updated_at:String(expected),stage_id:String(target)};
  if(String(targetPipeline)!==String(row.pipeline_id))payload.target_pipeline_id=String(targetPipeline);
  if(!Number.isSafeInteger(expected)||expected<=0)throw Error(message('refresh'));
  let saved;try{saved=JSON.parse(sessionStorage.getItem(key)||'null');}catch{throw Error(message('storage'));}
  if(verifyOnly&&!saved)return null;
  if(saved&&(String(saved.stage_id)!==String(target)||String(saved.target_pipeline_id||saved.expected_pipeline_id)!==String(targetPipeline)))throw Error(message('previous'));
  const command=saved||{...payload,request_id:crypto.randomUUID()};
  try{sessionStorage.setItem(key,JSON.stringify(command));}catch{throw Error(message('saved'));}
  const verifyUrl='/api/platform/crm/deals/move-stage?'+new URLSearchParams({request_id:command.request_id,expected_tenant_id:context.tenant_id,expected_user_id:context.user_id});
  let response,result;
  try{response=saved?await fetch(verifyUrl,{credentials:'same-origin'}):await fetch('/api/platform/crm/deals/move-stage',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({...command,expected_tenant_id:context.tenant_id,expected_user_id:context.user_id})});result=await response.json();}
  catch{throw Error(message('unknown'));}
  // Kommo can acknowledge a PATCH before a following read reflects it. Resolve
  // that explicit uncertain receipt once using the saved command's GET route.
  // Never repeat a write, replace its request ID, or retry rejected preflight.
  if(!saved&&!response.ok&&result.error==='board_outcome_unknown'&&result.keep_request!==false){
    try{response=await fetch(verifyUrl,{credentials:'same-origin'});result=await response.json();}
    catch{throw Error(message('unknown'));}
  }
  if(!response.ok||!result.success){
    if(result.keep_request===false)sessionStorage.removeItem(key);
    const reasons={kommo_subscription_required:'billing',kommo_stage_forbidden:'denied',
      kommo_deal_changed:'changed',board_changed_since_confirmation:'changed',board_source_sync_required:'refresh'};
    throw Error(message(reasons[result.error]||'unknown'));
  }
  if(result.state!=='confirmed'||String(result.lead_id)!==String(row.kommo_lead_id)||String(result.pipeline_id)!==String(targetPipeline)||String(result.status_id)!==String(target)||!Number.isSafeInteger(result.updated_at)||!/^[a-f0-9]{64}$/.test(result.source_revision||''))throw Error(message('receipt'));
  sessionStorage.removeItem(key);
  const updated={...row,stage_name:result.stage_name||'',pipeline_id:result.pipeline_id,source_revision:result.source_revision,status_id:result.status_id,source_updated_at:new Date(result.updated_at*1000).toISOString(),local_only:result.local_only===true,raw:result.local_only===true?row.raw:{...row.raw,pipeline_id:result.pipeline_id,status_id:result.status_id,updated_at:result.updated_at}};
  globalThis.document?.dispatchEvent(new CustomEvent('tenant-kommo-stage-confirmed',{detail:{context,row:updated}}));
  return updated;
}
