import React, {useEffect, useRef, useState} from 'react';
import {Button, Dialog, Portal, Stack} from '@chakra-ui/react';

const dragType = 'application/x-beintaskbot-stage';
const labels = {
  ru:{settings:'Настроить этап',drag:'Перетащить этап',pipeline:'Название воронки',stage:'Название этапа',color:'Цвет колонки',auto:'Цвет по умолчанию',save:'Сохранить',reset:'Сбросить настройки воронки к значениям Kommo',cancel:'Закрыть',error:'Не удалось сохранить настройки этапов. Обновите список и повторите попытку.',left:'Передвинуть влево',right:'Передвинуть вправо'},
  az:{settings:'Mərhələ ayarları',drag:'Mərhələni daşı',pipeline:'Vərəqin adı',stage:'Mərhələnin adı',color:'Sütunun rəngi',auto:'Standart rəng',save:'Saxla',reset:'Vərəqin Kommo ayarlarını bərpa et',cancel:'Bağla',error:'Mərhələ ayarları saxlanmadı. Siyahını yeniləyib təkrar yoxlayın.',left:'Sola çək',right:'Sağa çək'},
  en:{settings:'Stage settings',drag:'Drag stage',pipeline:'Pipeline name',stage:'Stage name',color:'Column color',auto:'Default color',save:'Save',reset:'Restore pipeline settings from Kommo',cancel:'Close',error:'Could not save stage settings. Refresh the list and try again.',left:'Move left',right:'Move right'},
};
const copy = () => labels[document.documentElement.lang] || labels.az;
const deleteLabels={"ru":{"title":"Удалить этап","confirm":"Удалить","cancel":"Отмена","body":"Можно удалить только пустой этап. Сделки не удаляются.","used":"Этап используется сделками или настройками. Удаление недоступно.","last":"Последний этап воронки удалить нельзя."},"az":{"title":"Mərhələni sil","confirm":"Sil","cancel":"Ləğv et","body":"Yalnız boş mərhələ silinə bilər. Sövdələşmələr silinmir.","used":"Mərhələ sövdələşmələrdə və ya ayarlarda istifadə olunur.","last":"Vərəqin son mərhələsini silmək olmaz."},"en":{"title":"Delete stage","confirm":"Delete","cancel":"Cancel","body":"Only an empty stage can be deleted. Deals are not deleted.","used":"This stage is in use by deals or settings.","last":"The last stage in a pipeline cannot be deleted."}};
const eraseCopy=()=>deleteLabels[document.documentElement.lang]||deleteLabels.az;
const stageMoveCopy=()=>({
  ru:{loading:'Проверяем сделки…',refresh:'Перепроверить',changed:'Список сделок или порядок этапов изменился. Проверьте ещё раз.',move:'Перенести и удалить',warning:(n,t)=>'Сделок будет перенесено: '+n+'. Этап назначения: «'+t+'» в этой же воронке. Сделки не удаляются.'},
  az:{loading:'Sövdələşmələr yoxlanılır…',refresh:'Yenidən yoxla',changed:'Sövdələşmələr və ya mərhələ sırası dəyişib. Yenidən yoxlayın.',move:'Köçür və sil',warning:(n,t)=>n+' sövdələşmə bu vərəqin «'+t+'» mərhələsinə köçürüləcək. Sövdələşmələr silinmir.'},
  en:{loading:'Checking deals…',refresh:'Check again',changed:'The deals or the stage order changed. Check again.',move:'Move and delete',warning:(n,t)=>n+' deal(s) will move to “'+t+'” in this pipeline. Deals are not deleted.'},
})[document.documentElement.lang]||{loading:'Yoxlanılır…',refresh:'Yenidən yoxla',changed:'Siyahı dəyişib. Yenidən yoxlayın.',move:'Köçür və sil',warning:(n,t)=>n+' sövdələşmə «'+t+'» mərhələsinə köçürüləcək.'};
const scope = source => {
  const member = window.tenantProfileSnapshot?.member;
  return member?.active === true && (source==='native'||member.role === 'owner') ? member : null;
};

export function useBoardColumnTools(source, onSaved) {
  const [dragging, setDragging] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const drag = useRef(null);
  const request = useRef(null);
  const clearDrag = () => {drag.current = null;setDragging(null);};

  useEffect(() => {
    const clear = () => {
      request.current?.abort();
      request.current = null;
      clearDrag();setBusy(false);setError('');
    };
    let fingerprint = identity();
    const changed = () => {const next = identity();if(next !== fingerprint){fingerprint=next;clear();}};
    for(const event of ['tenant-auth-invalid','tenant-auth-pending']) document.addEventListener(event,clear);
    document.addEventListener('tenant-profile',changed);
    return () => {
      request.current?.abort();
      for(const event of ['tenant-auth-invalid','tenant-auth-pending']) document.removeEventListener(event,clear);
      document.removeEventListener('tenant-profile',changed);
    };
  }, []);

  function identity() {
    const member = scope(source);
    const integrations = window.tenantProfileSnapshot?.integrations;
    const integration = (Array.isArray(integrations)?integrations:[]).filter(row=>['kommo','kommo_manual'].includes(row.provider))
      .map(({provider,account_domain,connected_at,status})=>[provider,account_domain,connected_at,status]);
    return JSON.stringify([member?.tenant_id,member?.telegram_id,source==='kommo'?integration:null]);
  }

  async function save(pipelineId, change) {
    const member = scope(source);
    if(!member||request.current)return false;
    const controller = new AbortController();
    const current = identity();
    request.current = controller;setBusy(true);setError('');
    let deletionError='';
    const query = new URLSearchParams({expected_tenant_id:member.tenant_id,expected_user_id:String(member.telegram_id)});
    try {
      const response = await fetch('/api/platform/crm/board-columns?'+query,{method:'POST',credentials:'same-origin',
        signal:controller.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({source,pipeline_id:String(pipelineId),...change})});
      const result = await response.json();
      if(['delete_stage','preview_delete_stage'].includes(change.action)&&response.status===409){const d=eraseCopy();deletionError=result.error==='last_pipeline_stage'?d.last:result.error==='stage_delete_preview_changed'?stageMoveCopy().changed:d.used;}
      if(!response.ok||result.success!==true||String(result.pipeline?.pipeline_id)!==String(pipelineId)
          ||!Array.isArray(result.pipeline.stages)||change.action==='delete_stage'&&result.pipeline.stages.some(stage=>String(stage.stage_id)===change.stage_id))throw Error();
      if(controller.signal.aborted||identity()!==current)return false;
      if(change.action==='preview_delete_stage'){
        const p=result.pipeline.deletion_preview;
        if(!p||String(p.stage_id)!==change.stage_id||!p.target_stage_id||String(p.target_stage_id)===change.stage_id||typeof p.target_stage_name!=='string'||!p.target_stage_name.trim()||!Number.isSafeInteger(p.deal_count)||p.deal_count<0||!(/^[0-9a-f]{64}$/).test(p.confirmation_token||''))throw Error('Invalid stage deletion preview');
        return p;
      }
      onSaved(result.pipeline);
      return true;
    } catch {
      if(!controller.signal.aborted&&identity()===current)setError(deletionError||copy().error);
      return false;
    } finally {
      if(request.current===controller){request.current=null;setBusy(false);}
    }
  }
  const target = (column, pipelineId, stageId) => !!column
    && column.pipelineId===String(pipelineId) && column.stageId!==String(stageId);
  const isColumnDrag = event => Array.from(event.dataTransfer?.types||[]).includes(dragType);
  const moveRelative = (pipelineId, stageId, anchorId, position) =>
    save(pipelineId,{action:'move_stage',stage_id:String(stageId),anchor_id:String(anchorId),position});

  function dropProps(pipelineId, stageId, axis='x') {
    return {
      'data-column-drop-target':target(dragging,pipelineId,stageId)?'':undefined,
      onDragOverCapture:event=>{
        if(!isColumnDrag(event))return;
        event.stopPropagation();
        if(!busy&&target(drag.current,pipelineId,stageId)){event.preventDefault();event.dataTransfer.dropEffect='move';}
      },
      onDropCapture:event=>{
        if(!isColumnDrag(event))return;
        event.stopPropagation();event.preventDefault();
        const column=drag.current;clearDrag();
        if(busy||!target(column,pipelineId,stageId))return;
        const bounds=event.currentTarget.getBoundingClientRect();
        void moveRelative(pipelineId,column.stageId,stageId,(axis==='y'?event.clientY<bounds.top+bounds.height/2:event.clientX<bounds.left+bounds.width/2)?'before':'after');
      },
    };
  }

  function startDrag(event, pipelineId, stageId) {
    event.stopPropagation();
    if(!scope(source)||busy){event.preventDefault();return;}
    const column = {pipelineId:String(pipelineId),stageId:String(stageId)};
    drag.current=column;setDragging(column);
    event.dataTransfer.effectAllowed='move';
    event.dataTransfer.setData(dragType,column.stageId);
    const wholeColumn = event.currentTarget.closest('[data-native-stage],[data-kommo-stage-key],[data-stage-settings-row]');
    if(wholeColumn&&event.dataTransfer.setDragImage)event.dataTransfer.setDragImage(wholeColumn,20,20);
  }
  return {busy,error,save,startDrag,clearDrag,dropProps,moveRelative};
}

export function BoardPipelineTools({pipeline, source, tools}) {
  const [open,setOpen]=useState(false),[name,setName]=useState(''),[newStage,setNewStage]=useState(null);
  const trigger=useRef(null),c=copy();
  const title=({ru:'Настроить воронку',en:'Pipeline settings',az:'Vərəq ayarları'})[document.documentElement.lang]||'Vərəq ayarları';
  const closeAfter=async action=>{if(await action)setOpen(false);};
  return <>
    <button type="button" className="outline" ref={trigger} disabled={tools.busy} title={title} aria-label={title}
      aria-expanded={open} onClick={()=>{setName(pipeline.name);setNewStage(null);setOpen(true);}}>⋯</button>
    <Dialog.Root open={open} onOpenChange={event=>{if(!tools.busy)setOpen(event.open);}} finalFocusEl={()=>trigger.current} placement="center" size="sm">
      <Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content bg="app.surface" color="app.ink" borderRadius="lg">
        <Dialog.Header><Dialog.Title>{title}</Dialog.Title></Dialog.Header>
        <Dialog.Body>
          <form onSubmit={event=>{event.preventDefault();void closeAfter(tools.save(pipeline.pipeline_id,{action:'rename_pipeline',name}));}}>
            <Stack gap="2"><label>{c.pipeline}<input value={name} required maxLength={180} onChange={event=>setName(event.target.value)}/></label>
              <Button type="submit" disabled={tools.busy||!name.trim()||name.trim()===pipeline.name.trim()}>{c.save}</Button></Stack>
          </form>
          {source==='native'&&(newStage?<form onSubmit={async event=>{
            event.preventDefault();
            if(newStage.name.trim()&&await tools.save(pipeline.pipeline_id,{action:'create_stage',stage_id:newStage.id,name:newStage.name.trim()}))setNewStage(null);
          }}><Stack mt="3" gap="2"><label>{c.stage}<input value={newStage.name} maxLength={180} required
              disabled={tools.busy} onChange={event=>setNewStage({...newStage,name:event.target.value})}/></label>
            <Button type="submit" disabled={tools.busy||!newStage.name.trim()}>{c.save}</Button>
          </Stack></form>:<Button type="button" variant="outline" mt="3" disabled={tools.busy}
            onClick={()=>setNewStage({id:'stage-'+crypto.randomUUID(),name:''})}>{({ru:'+ Добавить этап',en:'+ Add stage',az:'+ Mərhələ əlavə et'})[document.documentElement.lang]||'+ Mərhələ əlavə et'}</Button>)}
          {source==='kommo'&&pipeline.has_column_overrides&&<Button variant="outline" mt="3" height="auto" minH="44px" whiteSpace="normal"
            disabled={tools.busy} onClick={()=>void closeAfter(tools.save(pipeline.pipeline_id,{action:'reset'}))}>{c.reset}</Button>}
          {tools.error&&<p role="alert">{tools.error}</p>}
        </Dialog.Body>
        <Dialog.Footer><Button variant="outline" disabled={tools.busy} onClick={()=>setOpen(false)}>{c.cancel}</Button></Dialog.Footer>
      </Dialog.Content></Dialog.Positioner></Portal>
    </Dialog.Root>
  </>;
}

export function BoardColumnTools({tools, pipeline, stage, appearance, source, previous, next, inline=false, children}) {
  const [open,setOpen] = useState(false);
  const [pipelineName,setPipelineName] = useState('');
  const [stageName,setStageName] = useState('');
  const [color,setColor] = useState('');
  const [automatic,setAutomatic] = useState(false);
  const [confirming,setConfirming]=useState(false),[preview,setPreview]=useState(null);
  const c = copy(), d=eraseCopy(), m=stageMoveCopy(), trigger = useRef(null);
  const ownerTools=pipeline.can_manage_columns===true;
  if(!ownerTools&&(source!=='native'||stage.can_edit_stage_layout!==true))return null;
  const currentAutomatic=source==='kommo'?!stage.has_color_override:!stage.color;
  const nameChanged=stageName.trim()!==stage.name.trim();
  const colorChanged=ownerTools&&(automatic!==currentAutomatic||!automatic&&color!==appearance.color);
  const changeOpen = nextOpen => {
    if(nextOpen){
      setPipelineName(pipeline.name);
      setStageName(stage.name);
      setColor(appearance.color);
      setAutomatic(currentAutomatic);
    }
    setConfirming(false);setPreview(null);setOpen(nextOpen);
  };
  const closeAfter = async action => {if(await action)setOpen(false);};
  const stageId=String(stage.stage_id);
  const reviewDeletion=async()=>{
    setConfirming(true);setPreview(null);
    const result=await tools.save(pipeline.pipeline_id,{action:'preview_delete_stage',stage_id:stageId});
    if(result)setPreview(result);
  };
  const confirmDeletion=async()=>{
    if(!preview||tools.busy)return;
    const confirmed=await tools.save(pipeline.pipeline_id,{action:'delete_stage',stage_id:stageId,confirmation_token:preview.confirmation_token,confirm_move:preview.deal_count>0});
    if(confirmed)setOpen(false);
    else setPreview(null);
  };
  const editStage = () => tools.save(pipeline.pipeline_id,{
    action:'edit_stage',stage_id:String(stage.stage_id),
    ...(nameChanged?{name:stageName.trim()}:{}),...(colorChanged?{color:automatic?null:color}:{})
  });
  const forms=<Stack gap="3">
          {!inline&&ownerTools&&<form onSubmit={event=>{event.preventDefault();void closeAfter(tools.save(pipeline.pipeline_id,{action:'rename_pipeline',name:pipelineName}));}}>
            <Stack gap="2"><label>{c.pipeline}<input value={pipelineName} required maxLength={180} onChange={event=>setPipelineName(event.target.value)}/></label>
              <Button type="submit" disabled={tools.busy||!pipelineName.trim()||pipelineName.trim()===pipeline.name.trim()}>{c.save}</Button></Stack>
          </form>}
          <form onSubmit={event=>{event.preventDefault();void closeAfter(editStage());}}>
            <Stack gap="3" data-stage-form-fields="">
              <label style={{display:'grid',gap:6}}><span>{c.stage}</span><input value={stageName} required maxLength={180}
                style={{width:'100%',padding:'8px 10px',border:'1px solid var(--line)',borderRadius:8,background:'var(--card)'}}
                onChange={event=>setStageName(event.target.value)}/></label>
              {ownerTools&&<><label style={{display:'flex',alignItems:'center',gap:10}}><span>{c.color}</span><input type="color" value={color} disabled={automatic}
                style={{width:44,height:32,padding:3,border:'1px solid var(--line)',borderRadius:7,background:'var(--card)',cursor:automatic?'default':'pointer'}}
                onChange={event=>setColor(event.target.value)}/></label>
              <label style={{display:'flex',alignItems:'center',gap:8}}><input type="checkbox" checked={automatic} onChange={event=>setAutomatic(event.target.checked)}/> <span>{c.auto}</span></label></>}
              <Button type="submit" disabled={tools.busy||!stageName.trim()||!nameChanged&&!colorChanged}>{c.save}</Button></Stack>
          </form>
          {!inline&&<div style={{display:'flex',flexWrap:'wrap',gap:8}}>
            {previous&&<Button variant="outline" disabled={tools.busy} onClick={()=>void closeAfter(tools.moveRelative(pipeline.pipeline_id,stage.stage_id,previous,'before'))}>{inline?({ru:'Выше',en:'Move up',az:'Yuxarı'})[document.documentElement.lang]||'Yuxarı':c.left}</Button>}
            {next&&<Button variant="outline" disabled={tools.busy} onClick={()=>void closeAfter(tools.moveRelative(pipeline.pipeline_id,stage.stage_id,next,'after'))}>{inline?({ru:'Ниже',en:'Move down',az:'Aşağı'})[document.documentElement.lang]||'Aşağı':c.right}</Button>}
          </div>}
          {!inline&&source==='kommo'&&pipeline.has_column_overrides&&<Button variant="outline" whiteSpace="normal" height="auto" minH="44px"
            disabled={tools.busy} onClick={()=>void closeAfter(tools.save(pipeline.pipeline_id,{action:'reset'}))}>{c.reset}</Button>}
          {tools.error&&<p role="alert">{tools.error}</p>}
        </Stack>;
  return <div data-board-column-tools="" style={{display:'flex',alignItems:'center',gap:4,flexShrink:0,flexWrap:'wrap',justifyContent:'flex-end'}}>
    <button type="button" className="outline" draggable={!tools.busy} disabled={tools.busy} title={c.drag} aria-label={c.drag}
      style={{cursor:'grab',padding:'4px 7px',...(inline?{border:0,background:'transparent',color:'var(--muted)'}:{})}}
      onDragStart={event=>tools.startDrag(event,pipeline.pipeline_id,stage.stage_id)}
      onDragEnd={tools.clearDrag}
      onKeyDown={event=>{
        const before=event.key==='ArrowLeft'||inline&&event.key==='ArrowUp',after=event.key==='ArrowRight'||inline&&event.key==='ArrowDown';
        const anchor=before?previous:after?next:null;
        if(!anchor)return;
        event.preventDefault();
        void tools.moveRelative(pipeline.pipeline_id,stage.stage_id,anchor,before?'before':'after');
      }}>⋮⋮</button>
    {children}
    <button type="button" className="outline" ref={trigger} disabled={tools.busy} title={c.settings} aria-label={c.settings}
      style={{padding:'4px 7px',...(inline?{border:0,background:'transparent',color:'var(--muted)'}:{})}} aria-expanded={open} onClick={()=>changeOpen(true)}>{inline?<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true"><path d="M14.5 5.5 18.5 9.5M4 20l4.6-1.1L20 7.5 16.5 4 5.1 15.4 4 20Z"/></svg>:'⋯'}</button>
    <Dialog.Root open={open} onOpenChange={event=>{if(!tools.busy)changeOpen(event.open);}} finalFocusEl={()=>trigger.current} placement="center" size="sm">
      <Portal><Dialog.Backdrop/><Dialog.Positioner><Dialog.Content bg="app.surface" color="app.ink" borderRadius="lg">
        <Dialog.Header><Dialog.Title>{confirming?d.title+': '+stage.name:c.settings}</Dialog.Title></Dialog.Header>
        <Dialog.Body px="5" py="3" css={{'& input[type="color"]::-webkit-color-swatch':{borderRadius:"4px",border:0}}}>
          {confirming?<Stack>
            {preview?<Dialog.Description>{preview.deal_count>0?m.warning(preview.deal_count,preview.target_stage_name):d.body}</Dialog.Description>:tools.busy?<p role="status">{m.loading}</p>:null}
            {tools.error&&<p role="alert">{tools.error}</p>}
          </Stack>:forms}
        </Dialog.Body>
        <Dialog.Footer>
          {confirming?<><Button type="button" variant="outline" disabled={tools.busy} onClick={()=>{setConfirming(false);setPreview(null);}}>{d.cancel}</Button>
            {!preview&&!tools.busy?<Button type="button" variant="outline" onClick={()=>void reviewDeletion()}>{m.refresh}</Button>:
              <Button type="button" colorPalette="red" loading={tools.busy} disabled={tools.busy||!preview} onClick={()=>void confirmDeletion()}>{preview?.deal_count>0?m.move:d.confirm}</Button>}</>:
            <>{ownerTools&&source==='native'&&pipeline.stages?.length>1&&<Button type="button" variant="outline" colorPalette="red" disabled={tools.busy} onClick={()=>void reviewDeletion()}>{d.title}</Button>}
            <Button type="button" variant="outline" disabled={tools.busy} onClick={()=>changeOpen(false)}>{c.cancel}</Button></>}
        </Dialog.Footer>
      </Dialog.Content></Dialog.Positioner></Portal>
    </Dialog.Root>
  </div>;
}
