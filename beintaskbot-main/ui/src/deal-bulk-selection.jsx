import React,{useEffect,useId,useRef,useState} from 'react';
import {Box,Button,Dialog,Flex,Input,Portal,Spinner,Stack,Text} from '@chakra-ui/react';
import {stageStyle} from './deal-stage-style.js';

const translations={
 ru:{count:n=>'Выбрано: '+n,all:'Выбрать загруженные строки',select:'Выбрать сделку',assignee:'Сменить ответственного',task:'Добавить задачу',stage:'Изменить этап',delete:'Удалить',clear:'Снять выбор',cancel:'Отмена',close:'Закрыть',server:'Для массовой смены этапа или ответственного у внутренних сделок нужно обновление сервера.',apply:'Применить',choose:'Выберите вариант',loading:'Загрузка…',description:'Описание задачи',due:'Срок',unavailable:'Действие недоступно для выбранных сделок. Измени выбор и попробуй снова.',deleteText:n=>'Удалить из CRM выбранные сделки ('+n+')? В Kommo ничего не изменится.',result:(a,b,c)=>'Выполнено: '+a+' · Не выполнено: '+b+' · Не подтверждено: '+c,unknown:'Не повторяйте действие для неподтверждённых строк, пока не проверите их в CRM.'},
 az:{count:n=>'Seçilib: '+n,all:'Yüklənmiş sətirləri seç',select:'Sövdələşməni seç',assignee:'Məsulu dəyiş',task:'Tapşırıq əlavə et',stage:'Mərhələni dəyiş',delete:'Sil',clear:'Seçimi ləğv et',cancel:'Ləğv et',close:'Bağla',server:'Daxili sövdələşmələrdə kütləvi dəyişiklik üçün server yenilənməlidir.',apply:'Tətbiq et',choose:'Variantı seçin',loading:'Yüklənir…',description:'Tapşırığın təsviri',due:'Son tarix',unavailable:'Əməliyyat seçilmiş sövdələşmələr üçün mümkün deyil. Seçimi dəyişib yenidən cəhd edin.',deleteText:n=>n+' seçilmiş sövdələşmə CRM-dən silinsin? Kommo-da heç nə dəyişməyəcək.',result:(a,b,c)=>'İcra olundu: '+a+' · İcra olunmadı: '+b+' · Təsdiqlənmədi: '+c,unknown:'Təsdiqlənməyən sətirləri CRM-də yoxlamadan əməliyyatı təkrarlamayın.'},
 en:{count:n=>'Selected: '+n,all:'Select loaded rows',select:'Select deal',assignee:'Change assignee',task:'Add task',stage:'Change stage',delete:'Delete',clear:'Clear selection',cancel:'Cancel',close:'Close',server:'Bulk stage and assignee changes for internal deals require a server update.',apply:'Apply',choose:'Choose an option',loading:'Loading…',description:'Task description',due:'Due date',unavailable:'This action is unavailable for the selected deals. Change the selection and try again.',deleteText:n=>'Delete the '+n+' selected deals from CRM? Nothing will change in Kommo.',result:(a,b,c)=>'Completed: '+a+' · Failed: '+b+' · Unconfirmed: '+c,unknown:'Check unconfirmed rows in CRM before trying the action again.'}
};
const availabilityCopy={
 ru:{already:n=>'Уже на выбранном этапе или назначено ранее: '+n,progress:(a,b)=>'Обработано '+a+' из '+b,working:'Массовое действие выполняется',part:(a,b)=>'Смена этапа доступна для '+a+' из '+b+' выбранных сделок. Остальные не изменятся.',apply:n=>'Изменить этап у '+n,kommo:'Синхронизация Kommo активна. Чтобы не менять сделки в Kommo, массовый перенос заблокирован.',read:'Не удалось загрузить доступные этапы с сервера. Закрой окно и попробуй снова.'},
 az:{already:n=>'Dəyişiklik tələb olunmadı: '+n,progress:(a,b)=>a+' / '+b+' işlənib',working:'Kütləvi əməliyyat davam edir',part:(a,b)=>b+' sövdələşmədən '+a+' üçün mərhələ dəyişdirilə bilər. Qalanları dəyişməyəcək.',apply:n=>n+' sövdələşmənin mərhələsini dəyiş',kommo:'Kommo sinxronizasiyası aktivdir.',read:'Mövcud mərhələlər yüklənmədi. Yenidən cəhd edin.'},
 en:{already:n=>'Already at the requested value: '+n,progress:(a,b)=>'Processed '+a+' of '+b,working:'Bulk action in progress',part:(a,b)=>'Stage can be changed for '+a+' of '+b+' selected deals. The others will not change.',apply:n=>'Change stage for '+n,kommo:'Kommo sync is active. Bulk moves are blocked to avoid changes in Kommo.',read:'Could not load the available stages. Close the dialog and try again.'}
};
const actions=['assignee','task','stage','delete'];
function ActionIcon({kind}){
 const paths={assignee:'M3 9a6 6 0 0 1 11-3m1-3v4h-4M15 9a6 6 0 0 1-11 3m-1 3v-4h4',task:'M9 5v4h3M16 9a7 7 0 1 1-14 0 7 7 0 0 1 14 0Z',stage:'M3 14V6m4 8V3m4 11V8m4 6V4',delete:'M3 5h12M7 5V3h4v2M5 5l1 10h6l1-10'};
 return <svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={paths[kind]}/></svg>;
}
const bulkFieldStyle={minH:'44px',h:'44px',w:'full',borderWidth:'1px',borderColor:'app.line',borderRadius:'md',
 bg:'app.surface',color:'app.ink',_hover:{borderColor:'app.muted'},_focusVisible:{outline:'1px solid #18345a',outlineOffset:'0',borderColor:'#18345a',boxShadow:'none'}};

function BulkField({label,children}){
 return <Stack as="label" gap="1.5"><Text as="span" fontSize="sm" fontWeight="600">{label}</Text>{children}</Stack>;
}
function BulkChoice({label,options,value,onChange,stage,disabled}){
 const [open,setOpen]=useState(false),[geometry,setGeometry]=useState({above:false,max:250}), pickerRef=useRef(null), trigger=useRef(null),listId=useId();
 const groups=new Map(),active=options.find(item=>String(item.id)===value);
 for(const option of options){
  const key=stage?(option.pipeline_id||option.fields?.pipeline_id||''):'';
  if(!groups.has(key))groups.set(key,{name:stage?option.pipeline_name:'',options:[]});
  groups.get(key).options.push(option);
 }
 function close(restore=false){setOpen(false);if(restore)trigger.current?.focus();}
 useEffect(()=>{
   if(!open)return;
   const outside=event=>{if(!pickerRef.current?.contains(event.target))close();};
   const position=()=>{
     const rect=pickerRef.current?.getBoundingClientRect();
     if(!rect)return;
     const viewHeight=window.visualViewport?.height||window.innerHeight;
     const below=viewHeight-rect.bottom-12,above=rect.top-12,cap=Math.min(250,Math.round(viewHeight*.40));
     const up=below<cap&&above>below;
     setGeometry({above:up,max:Math.max(32,Math.min(cap,Math.floor(up?above:below)))});
   };
   position();
   window.addEventListener('resize',position);
   window.visualViewport?.addEventListener('resize',position);
   const first=pickerRef.current?.querySelector('[aria-selected=true]')||pickerRef.current?.querySelector('[role=option]');
   first?.focus();
   document.addEventListener('pointerdown',outside);
   return()=>{document.removeEventListener('pointerdown',outside);window.removeEventListener('resize',position);window.visualViewport?.removeEventListener('resize',position);};
 },[open]);
 const onKeyDown=event=>{
  if(event.key==='Escape'&&open){event.preventDefault();event.stopPropagation();close(true);return;}
  if(!open&&event.target===trigger.current&&['ArrowDown','ArrowUp'].includes(event.key)){event.preventDefault();setOpen(true);return;}
  if(!open||!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;
  const items=[...pickerRef.current.querySelectorAll('[role=option]')],i=items.indexOf(document.activeElement);
  const next=event.key==='Home'?0:event.key==='End'?items.length-1:Math.max(0,Math.min(items.length-1,i+(event.key==='ArrowDown'?1:-1)));
  if(items[next]){event.preventDefault();items[next].focus();}
 };
 return <Stack ref={pickerRef} gap="1.5" position="relative" onKeyDown={onKeyDown} onBlur={event=>{
   if(open&&event.relatedTarget&&!event.currentTarget.contains(event.relatedTarget))close();
 }}>
  <Text as="span" fontSize="sm" fontWeight="600">{label}</Text>
  <Button type="button" ref={trigger} variant="outline" {...bulkFieldStyle} px="3" justifyContent="space-between" gap="3"
    aria-label={label} aria-haspopup="listbox" aria-expanded={open} aria-controls={open?listId:undefined} disabled={disabled||!options.length}
    onClick={()=>open?close():setOpen(true)} data-bulk-choice-trigger="">
    <Text as="span" color={active?'app.ink':'app.muted'} textAlign="start" truncate fontWeight="500">{active?.label||label}</Text>
    <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true" style={{flexShrink:0,transform:open?'rotate(180deg)':'none'}}><path d="m4 6 4 4 4-4"/></svg>
  </Button>
  {open&&<Box id={listId} role="listbox" aria-label={label} data-bulk-choice-list="" position="absolute"
    top={geometry.above?undefined:"calc(100% + 4px)"} bottom={geometry.above?"calc(100% + 4px)":undefined}
    insetInline="0" zIndex="5" maxH={geometry.max+"px"} overflowY="auto" overscrollBehavior="contain"
    bg="app.surface" borderWidth="1px" borderColor="app.line" borderRadius="lg" shadow="md" p="1">
    {[...groups].map(([key,group],g)=><Box key={key} role={group.name?'group':undefined} aria-label={group.name||undefined}
      borderTopWidth={g?'1px':0} borderColor="app.line" mt={g?'1':0} pt={g?'1':0}>
      {group.name&&<Text px="2.5" pt="2" pb="1" fontSize="xs" fontWeight="semibold" color="app.muted">{group.name}</Text>}
      {group.options.map((item,index)=>{
        const selected=String(item.id)===value;
        const color=stageStyle(item.color,index).color;
        return <Button key={item.id} type="button" role="option" aria-selected={selected} tabIndex={-1} variant="ghost"
          w="full" h="auto" minH="38px" px="2.5" py="1.5" justifyContent="flex-start" textAlign="start" gap="2.5"
          bg={selected?'app.raised':undefined} _hover={{bg:'app.raised'}} _focusVisible={{bg:'app.raised',outline:'1px solid #18345a',outlineOffset:'-1px'}}
          fontWeight={selected?'600':'400'} whiteSpace="normal" onClick={()=>{onChange(String(item.id));close(true);}}>
          {stage&&<Box as="span" aria-hidden="true" w="9px" h="9px" borderRadius="full" flexShrink="0" bg={color}/>}
          <Text as="span" overflowWrap="anywhere">{stage?(item.stage_name||item.label):item.label}</Text>
        </Button>;
      })}
    </Box>)}
  </Box>}
 </Stack>;
}

export function useDealBulkSelection({rows,keyOf,enabled,refresh,language}){
 const c=translations[language]||translations.az;
 const msg=availabilityCopy[language]||availabilityCopy.az;
 const [chosen,setChosen]=useState(()=>new Set()),[review,setReview]=useState(null),[details,setDetails]=useState(null);
 const [choice,setChoice]=useState(''),[description,setDescription]=useState(''),[due,setDue]=useState('');
 const [progress,setProgress]=useState(null);
 const [status,setStatus]=useState(null),[busy,setBusy]=useState(false),[done,setDone]=useState(false),[held,setHeld]=useState(()=>new Set());
 const mounted=useRef(false),flight=useRef(null),request=useRef(0),allRef=useRef(null),trigger=useRef(null),dialogRef=useRef(null);
 const api=window.tenantDealBulk;
 const limit=api?.limit||100;
 const visible=rows.filter(row=>!held.has(keyOf(row))&&!api?.isHeld?.(row));
 const selected=visible.filter(row=>chosen.has(keyOf(row)));
 const all=visible.length>0&&selected.length===Math.min(visible.length,limit);
 useEffect(()=>{mounted.current=true;return()=>{mounted.current=false;request.current++;flight.current?.abort();};},[]);
 useEffect(()=>{if(allRef.current)allRef.current.indeterminate=selected.length>0&&!all;},[all,selected.length]);
 useEffect(()=>{const keys=new Set(rows.map(keyOf));setChosen(previous=>{
  const next=new Set([...previous].filter(key=>keys.has(key)));
  return next.size===previous.size?previous:next;
 });},[rows,keyOf]);
 const close=()=>{if(!flight.current){request.current++;setReview(null);}};
 const toggle=key=>setChosen(previous=>{const next=new Set(previous);if(next.has(key))next.delete(key);else if(next.size<limit)next.add(key);return next;});
 const open=async (action,event)=>{
  if(!selected.length||!api||flight.current)return;
  trigger.current=event.currentTarget;
  const serial=++request.current;
  const snapshot=selected.map(row=>row._nativeDeal||row);
  setChoice('');setDescription('');setDue('');setDone(false);setDetails(null);setStatus(null);setProgress(null);
  setReview({action,rows:snapshot,keys:selected.map(keyOf)});
  try{
    const result=await api.options(action,snapshot);
    if(mounted.current&&serial===request.current)setDetails(result);
  }catch{if(mounted.current&&serial===request.current)setDetails({supported:0,options:[],reason:'options_read_failed'});}
 };
 const option=details?.options?.find(x=>String(x.id)===choice);
 const dates=due?new Date(due):null;
 const eligible=review&&details?(details.eligibleKeys?review.rows.filter(row=>details.eligibleKeys.includes(api.key(row))):details.supported===review.rows.length?review.rows:[]):[];
 const partial=review?.action==='stage'&&eligible.length>0&&eligible.length<review.rows.length;
 const available=Boolean(review&&details)&&eligible.length>0&&(eligible.length===review.rows.length||partial)&&!review.keys.some(key=>!selected.some(row=>keyOf(row)===key));
 const reason=details?.reason==='native_bulk_server_unavailable'?c.server:details?.reason==='kommo_not_offline'?msg.kommo:details?.reason==='options_read_failed'?msg.read:c.unavailable;
 const ready=available&&(review?.action==='delete'||review?.action==='task'&&description.trim()&&dates&&Number.isFinite(dates.getTime())||option);
 const apply=async ()=>{
  if(!ready||!review||flight.current||done)return;
  const controller=new AbortController();flight.current=controller;setBusy(true);setProgress({completed:0,total:eligible.length});
  const fields=review.action==='task'?{text:description.trim(),due_at:dates.toISOString()}:review.action==='stage'?option.fields||option:review.action==='assignee'?{id:choice}:{};
  let result;
  try{result=await api.apply(review.action,eligible,fields,{signal:controller.signal,onProgress:(completed,total)=>{
    if(mounted.current&&flight.current===controller&&Number.isInteger(completed)&&total===eligible.length)
      setProgress({completed:Math.max(0,Math.min(total,completed)),total});
  }});}
  catch{result={confirmed:[],failed:[],uncertain:(partial?eligible.map(row=>api.key(row)):review.keys).map(key=>({key}))};}
  finally{flight.current=null;}
  if(result.confirmed.length||result.uncertain.length)void refresh?.();
  if(!mounted.current)return;
  setBusy(false);setDone(true);setStatus(result);
  const uncertain=new Set(result.uncertain.map(x=>x.key));
  setHeld(previous=>new Set([...previous,...uncertain]));
  setChosen(previous=>new Set([...previous].filter(key=>!uncertain.has(key)&&!result.confirmed.includes(key)&&!result.already?.includes(key))));
 };
 return {
  enabled:enabled&&Boolean(api),c,
  allProps:{ref:allRef,type:'checkbox','aria-label':c.all,title:visible.length>limit?c.all+' ('+limit+')':c.all,checked:all,disabled:busy||!visible.length,onChange:()=>setChosen(all?new Set():new Set(visible.slice(0,limit).map(keyOf)))},
  rowProps:row=>({type:'checkbox','aria-label':c.select+': '+row.name,checked:chosen.has(keyOf(row)),disabled:busy||held.has(keyOf(row))||api?.isHeld?.(row)||!chosen.has(keyOf(row))&&chosen.size>=limit,onChange:()=>toggle(keyOf(row))}),
  selected:chosen,
  toolbar:enabled&&api&&selected.length>0?<Flex data-deal-bulk-toolbar="" bg="app.raised" borderBottomWidth="1px" borderColor="app.line" align="center" gap="2" wrap="wrap" px="3" py="2">
     <Text fontWeight="600" role="status">{c.count(selected.length)}</Text>
     {actions.map(action=><Button key={action} variant="ghost" size="sm" colorPalette={action==='delete'?'red':undefined} disabled={busy} onClick={event=>void open(action,event)}><ActionIcon kind={action}/>{c[action]}</Button>)}
     <Button variant="ghost" size="sm" disabled={busy} onClick={()=>setChosen(new Set())}>{c.clear}</Button>
  </Flex>:null,
  dialog:<Dialog.Root open={!!review} onOpenChange={e=>{if(!e.open)close();}} role={review?.action==='delete'?'alertdialog':'dialog'} placement="center" size="sm"
     onEscapeKeyDown={event=>{const field=dialogRef.current?.querySelector('[data-bulk-choice-trigger][aria-expanded="true"]');if(field){event.preventDefault();field.click();field.focus();}}}
     finalFocusEl={()=>trigger.current?.isConnected?trigger.current:allRef.current}>
     <Portal><Dialog.Backdrop/><Dialog.Positioner px="3" css={{'&:has([data-bulk-choice-list])':{overflow:"visible"}}}><Dialog.Content ref={dialogRef} data-bulk-action-modal=""
       css={{'&:has([data-bulk-choice-list])':{overflow:"visible !important"}}} bg="app.surface" color="app.ink" borderWidth="1px" borderColor="app.line" borderRadius="xl" shadow="lg">
       <Dialog.Header px="5" py="4" borderBottomWidth="1px" borderColor="app.line"><Dialog.Title fontSize="lg" fontWeight="600">{review&&c[review.action]}{review&&' · '+review.rows.length}</Dialog.Title></Dialog.Header>
       <form onSubmit={e=>{e.preventDefault();void apply();}}>
       <Dialog.Body px="5" py="4"><Stack gap="3">
         {!details?<Flex align="center" gap="2.5" role="status"><Spinner size="sm" color="brand.500" aria-hidden="true"/><Text fontSize="sm">{c.loading}</Text></Flex>:!available&&!done?<Text role="alert">{reason}</Text>:null}
         {partial&&!done&&<Text role="status">{msg.part(eligible.length,review.rows.length)} {details.reason?reason:""}</Text>}
         {details&&review?.action==='delete'&&!done&&<Dialog.Description>{c.deleteText(review.rows.length)}</Dialog.Description>}
         {details&&available&&!done&&['assignee','stage'].includes(review?.action)&&<BulkChoice label={c.choose} options={details.options} value={choice} onChange={setChoice} stage={review.action==='stage'} disabled={busy}/>}
         {details&&available&&!done&&review?.action==='task'&&<>
           <BulkField label={c.description}><Input {...bulkFieldStyle} aria-label={c.description} value={description} onChange={e=>setDescription(e.target.value)} maxLength={1800} required disabled={busy}/></BulkField>
           <BulkField label={c.due}><Input {...bulkFieldStyle} aria-label={c.due} type="datetime-local" value={due} onChange={e=>setDue(e.target.value)} required disabled={busy}/></BulkField>
         </>}
         {busy&&progress&&<Box data-bulk-progress="" p="3" borderWidth="1px" borderColor="app.line" borderRadius="md" bg="app.raised">
           <Flex align="center" justify="space-between" gap="3" wrap="wrap" mb="2">
             <Flex align="center" gap="2"><Spinner size="sm" color="brand.500" aria-hidden="true"/><Text fontSize="sm" fontWeight="600">{msg.working}</Text></Flex>
             <Flex align="center" gap="2" fontSize="sm" fontVariantNumeric="tabular-nums"><Text>{msg.progress(progress.completed,progress.total)}</Text><Text data-bulk-progress-percent="" fontWeight="700" minW="3em" textAlign="end">{Math.floor(progress.completed*100/progress.total)}%</Text></Flex>
           </Flex>
           <Box role="progressbar" aria-label={msg.working} aria-valuemin={0} aria-valuemax={progress.total} aria-valuenow={progress.completed}
             h="6px" borderRadius="full" bg="app.line" overflow="hidden">
             <Box h="full" borderRadius="full" bg="brand.500" transition="width 160ms ease" style={{width:((progress.completed/progress.total)*100)+'%'}}/>
           </Box>
         </Box>}
         {status&&<Box role="status"><Text>{c.result(status.confirmed.length,status.failed.length,status.uncertain.length)}</Text>{Boolean(status.already?.length)&&<Text>{msg.already(status.already.length)}</Text>}{status.uncertain.length>0&&<Text>{c.unknown}</Text>}</Box>}
       </Stack></Dialog.Body>
       <Dialog.Footer px="5" py="3" borderTopWidth="1px" borderColor="app.line" flexWrap="wrap"><Button type="button" variant="outline" disabled={busy} onClick={close}>{done?c.close:c.cancel}</Button>
       {!done&&<Button type="submit" disabled={!ready||busy} loading={busy} colorPalette={review?.action==='delete'?'red':'brand'}>{review?.action==='delete'?c.delete:partial?msg.apply(eligible.length):c.apply}</Button>}</Dialog.Footer>
       </form>
     </Dialog.Content></Dialog.Positioner></Portal>
  </Dialog.Root>
 };
}