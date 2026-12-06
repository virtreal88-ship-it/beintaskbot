/* Explicit source-to-employee access bindings. Never changes channel connections. */
(()=>{'use strict';
const endpoint='/api/platform/ai/dialogs/sources';
const rosterEndpoint='/api/platform/integrations/tiktok/zernio/dialogs/roster';
const zernioWords={
 ru:{name:'TikTok (Zernio)',missing:'Настройка доступа к TikTok (Zernio) недоступна.',target:'У сотрудника нет права просмотра диалогов или его доступ отозван.'},
 az:{name:'TikTok (Zernio)',missing:'TikTok (Zernio) giriş ayarı əlçatan deyil.',target:'Əməkdaşın dialoqlara baxış icazəsi yoxdur və ya ləğv edilib.'},
 en:{name:'TikTok (Zernio)',missing:'TikTok (Zernio) access settings are unavailable.',target:'The employee cannot view dialogues or their access was revoked.'}
};
const sourceUUID=/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const words={ru:{title:'Источники диалогов',help:'Выберите источники этого сотрудника. Один источник может быть связан с несколькими сотрудниками. При «Сам» видны только выбранные источники; без привязок список пуст. Номер WhatsApp сотрудника сам по себе не даёт доступа. Подключения и номера не меняются.',loading:'Загрузка источников…',save:'Сохранить источники',saved:'Привязки сохранены.',empty:'Нет подключённых источников.',unassigned:'Неназначенные источники скрыты при правах «Сам» и «Отдел». Эти ограничения можно сохранить без распределения всех источников.',kommo:'Источники Kommo скрыты при правах «Сам» и «Отдел», пока проверенные привязки не поддерживаются.',error:'Не удалось сохранить источники. Обновите карточку и повторите.',inactive:' (неактивен)'},az:{title:'Dialoq mənbələri',help:'Əməkdaşın mənbələrini seçin. Eyni mənbə bir neçə əməkdaşa aid ola bilər. «Özü» yalnız seçilmiş mənbələri göstərir; təyinat yoxdursa, siyahı boşdur. Əməkdaşın WhatsApp nömrəsi özü giriş hüququ vermir. Bağlantılar və nömrələr dəyişmir.',loading:'Mənbələr yüklənir…',save:'Mənbələri yadda saxla',saved:'Bağlantılar yadda saxlandı.',empty:'Qoşulmuş mənbə yoxdur.',unassigned:'Təyin edilməmiş mənbələr «Özü» və «Şöbə» hüquqlarında gizlidir. Məhdudiyyətləri bütün mənbələri təyin etmədən saxlamaq olar.',kommo:'Təsdiqlənmiş təyinatlar dəstəklənənədək Kommo mənbələri «Özü» və «Şöbə» hüquqlarında gizlidir.',error:'Mənbələr yadda saxlanmadı. Kartı yeniləyin və təkrarlayın.',inactive:' (deaktiv)'},en:{title:'Conversation sources',help:'Select this employee’s sources. A source can be shared by several employees. Self shows only selected sources; no assignments means an empty list. An employee’s WhatsApp number alone does not grant access. Connections and numbers are not changed.',loading:'Loading sources…',save:'Save sources',saved:'Source assignments saved.',empty:'No connected sources.',unassigned:'Unassigned sources are hidden under Self and Department. These restrictions can be saved without assigning every source.',kommo:'Kommo sources are hidden under Self and Department until verified source assignments are supported.',error:'Sources could not be saved. Refresh the card and try again.',inactive:' (inactive)'}};
const element=(tag,text)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;return node};
let nextPicker=0;
const pickerWords={
 ru:{choose:'Выбрать источники',remove:'Убрать',search:'Поиск по названию'},
 az:{choose:'Mənbələri seçin',remove:'Sil',search:'Ad üzrə axtarış'},
 en:{choose:'Choose sources',remove:'Remove',search:'Search by name'}
};
// The agent and employee editors share the same chip and checkbox control.
function sourcePicker(title,onChange,{searchable=false,chooseLabel}={}){
 const t=pickerWords[window.tenantI18n?.language]||pickerWords.ru;
 const picker=element('div'),field=element('div'),chips=element('div'),list=element('div');
 const toggle=element('button'),arrow=element('span'),options=element('div');
 picker.className='staff-source-picker';field.className='staff-source-field';
 chips.className='staff-source-chips';list.className='staff-source-options';
 list.id='staff-source-options-'+(++nextPicker);
 list.setAttribute('role','group');list.setAttribute('aria-label',title);
 toggle.type='button';toggle.disabled=true;toggle.className='staff-source-toggle';toggle.setAttribute('aria-controls',list.id);
 arrow.className='staff-source-chevron';arrow.setAttribute('aria-hidden','true');
 toggle.append(element('span',chooseLabel||t.choose),arrow);field.append(chips,toggle);picker.append(field,list);
 const search=searchable?element('input'):null;
 if(search){
  search.type='search';search.placeholder=t.search;search.setAttribute('aria-label',t.search);
  list.append(search);
  search.oninput=filter;
 }
 list.append(options);
 function filter(){
  const query=search?.value.trim().toLocaleLowerCase()||'';
  for(const label of options.children)label.hidden=!label.textContent.toLocaleLowerCase().includes(query);
 }
 function setOpen(open){list.hidden=!open;toggle.setAttribute('aria-expanded',String(open));}
 setOpen(false);
 toggle.onclick=()=>{setOpen(list.hidden);if(!list.hidden)search?.focus();};
 picker.onkeydown=e=>{if(e.key==='Escape'&&!list.hidden){e.preventDefault();e.stopPropagation();setOpen(false);toggle.focus();}};
 picker.onfocusout=e=>{if(e.relatedTarget&&!picker.contains(e.relatedTarget))setOpen(false);};
 function render(rows,selected,busy=false){
  toggle.disabled=busy||!rows.length;chips.replaceChildren();
  const current=new Map([...options.querySelectorAll('input')].map(input=>[input.dataset.source,input]));
  const same=rows.length===current.size&&rows.every(row=>current.get(row.id)?.parentElement.lastChild.textContent===row.name);
  if(!same)options.replaceChildren();
  for(const row of rows){
   let input=same&&current.get(row.id);
   if(!input){
    const label=element('label');label.className='staff-source-option';
    input=element('input');input.type='checkbox';input.dataset.source=row.id;
    input.onchange=()=>onChange(row.id,input.checked);
    label.append(input,element('span',row.name));options.append(label);
   }
   input.checked=selected.has(row.id);input.disabled=busy;
   if(!input.checked)continue;
   const chip=element('span');chip.className='staff-source-chip';
   const remove=element('button','×');remove.type='button';remove.disabled=busy;
   remove.setAttribute('aria-label',t.remove+': '+row.name);
   remove.onclick=()=>{toggle.focus();onChange(row.id,false);};
   chip.append(element('span',row.name),remove);chips.append(chip);
  }
  filter();
 }
 return {element:picker,render,close:()=>setOpen(false)};
}
 const sourcePickers=new WeakMap();
 function renderSourcePicker(box,host,title,settings){
  if(!box||!host)return;
  let picker=sourcePickers.get(box);
  if(!picker){
   picker=sourcePicker(title,(id,on)=>{
    const option=[...box.options].find(row=>row.value===id);
    if(option){option.selected=on;box.dispatchEvent(new Event('change',{bubbles:true}));}
   },settings);
   sourcePickers.set(box,picker);
   box.hidden=true;host.replaceChildren(picker.element);
  }
  picker.render([...box.options].map(row=>({id:row.value,name:row.textContent})),
    new Set([...box.selectedOptions].map(row=>row.value)));
 }

sourcePicker.attachSelect=renderSourcePicker;
window.tenantDialogSourcePicker=sourcePicker;
document.addEventListener('tenant-member-card-open',event=>{
 const {member,profile,container,isCurrent,zernioRoster}=event.detail||{};
 if(!container||profile?.role!=='owner'||profile.active===false||typeof isCurrent!=='function')return;
 const lang=window.tenantI18n?.language;
 const t={...(words[lang]||words.ru),...(pickerWords[lang]||pickerWords.ru)};
 const zt=zernioWords[lang]||zernioWords.ru;
 const rosterSource=typeof zernioRoster?.source_id==='string'&&sourceUUID.test(zernioRoster.source_id)?zernioRoster.source_id:null;
 const actor=Number(member.telegram_id);
 let busy=false,rows=[],selected=new Set();
 const heading=element('h3',t.title),help=element('p',t.help),status=element('p',t.loading);
 const save=element('button',t.save);
 const picker=sourcePicker(t.title,(id,checked)=>{
  if(busy)return;
  if(checked)selected.add(id);else selected.delete(id);
  buttons();
 });
 status.setAttribute('role','status');save.type='button';save.disabled=true;save.className='btn staff-source-save';
 container.replaceChildren(heading,help,status,picker.element,save);
 const valid=()=>isCurrent()&&container.isConnected;
 const identity={expected_tenant_id:String(profile.tenant_id),expected_user_id:String(profile.telegram_id)};
 async function request(body){
  const response=await fetch(endpoint,{method:body?'POST':'GET',credentials:'same-origin',
   headers:{...(body?{'Content-Type':'application/json'}:{}),'X-Tenant-Id':identity.expected_tenant_id,'X-User-Id':identity.expected_user_id},
   ...(body?{body:JSON.stringify({...body,...identity})}:{})});
  const data=await response.json();
  if(!response.ok||!data.success)throw Error(data.error||t.error);
  return data.result;
 }
 async function rosterRequest(body){
  const payload={...identity,source_id:rosterSource,...body};
  const query=body?'':'?'+new URLSearchParams(payload);
  const response=await fetch(rosterEndpoint+query,{method:body?'POST':'GET',credentials:'same-origin',
   cache:'no-store',redirect:'error',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}:{})});
  const data=await response.json();
  if(!response.ok)throw Error(data.error==='employee_unavailable'?zt.target:t.error);
  const source=data.source;
  if(source?.source_id!==rosterSource||source.provider!=='tiktok'||source.active!==true||
      !/^[a-f0-9]{64}$/.test(source.binding_revision||'')||!Number.isSafeInteger(source.revision)||source.revision<0||
      !Array.isArray(source.employee_ids)||source.employee_ids.some(id=>!Number.isSafeInteger(id)||id<=0)||
      (body&&source.binding_revision!==body.expected_binding_revision))throw Error(t.error);
  return {...source,name:zt.name,zernio:true};
 }
 async function loadSources(){
  if(!rosterSource)return request();
  const [legacy,zernio]=await Promise.allSettled([request(),rosterRequest()]);
  // An unavailable exact Zernio roster is not a reason to offer the old transport.
  const legacyResult=legacy.status==='fulfilled'?legacy.value:{};
  const sources=(legacyResult.sources||[]).filter(row=>row.provider!=='tiktok');
  if(zernio.status==='fulfilled')sources.push(zernio.value);
  return {...legacyResult,sources,zernioMissing:zernio.status!=='fulfilled',legacyMissing:legacy.status!=='fulfilled'};
 }
 const isZernio=source=>!!rosterSource&&source.zernio===true&&source.source_id===rosterSource;
 const sourceKey=source=>isZernio(source)?'zernio:'+source.source_id:source.source_id;
 const assigned=source=>source.employee_ids.map(Number).includes(actor);
 const changed=()=>rows.some(s=>selected.has(sourceKey(s))!==assigned(s));
 function buttons(){
  save.disabled=busy||!changed();
  picker.render(rows.map(source=>({id:sourceKey(source),name:source.name})),selected,busy);
 }
 function render(result){
  rows=(result.sources||[]).filter(source=>source.active===true&&source.removed!==true);
  selected=new Set(rows.filter(assigned).map(sourceKey));
  picker.close();buttons();
  const check=result.preflight||{};
  const visible=new Set(rows.map(source=>source.source_id));
  status.textContent=result.zernioMissing?zt.missing:result.legacyMissing?t.error:
   !rows.length?t.empty:check.kommo_source_mapping_required?t.kommo:
   check.unassigned_sources?.some(source=>visible.has(source.source_id))?t.unassigned:'';
 }
 loadSources().then(result=>{if(valid())render(result)}).catch(error=>{if(valid())status.textContent=error.message||t.error});
 save.addEventListener('click',async()=>{
  if(busy||!valid()||!changed())return;
  busy=true;picker.close();buttons();
  try{
   const changes=rows.filter(source=>selected.has(sourceKey(source))!==assigned(source));
   for(const source of changes){
    if(!valid())return;
    const ids=source.employee_ids.map(Number).filter(id=>id!==actor);
    if(selected.has(sourceKey(source)))ids.push(actor);
    let refreshed;
    if(isZernio(source)){
     if(!Number.isSafeInteger(actor)||actor<=0)throw Error(t.error);
     refreshed=await rosterRequest({employee_ids:ids,expected_revision:source.revision,
      expected_binding_revision:source.binding_revision});
    }else{
     const result=await request({source_id:source.source_id,employee_ids:ids,expected_revision:Number(source.revision),...(['tiktok','instagram'].includes(source.provider)?{provider:source.provider}:{})});
     refreshed=result.sources?.find(s=>s.source_id===source.source_id);
    }
    if(!valid())return;
    // Preserve returned revisions/assignments before another write or retry.
    if(refreshed)rows=rows.map(s=>sourceKey(s)===sourceKey(source)?refreshed:s);
   }
   const refreshed=await loadSources();
   if(valid()){render(refreshed);if(!refreshed.zernioMissing&&!refreshed.legacyMissing)status.textContent=t.saved;}
  }catch(error){if(valid())status.textContent=error.message||t.error;}
  finally{busy=false;if(valid())buttons();}
 });
});
})();
