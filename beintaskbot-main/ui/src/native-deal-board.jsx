import {cardDragFootprint,kanbanDropColumn} from "./kanban-drop.js";
import { CompanyPriorityBadge } from "./company-priority-badge";
import React, {useEffect, useRef, useState} from 'react';
import {useDealCardActivation} from './deal-card-activation.js';
import {stageStyle} from './deal-stage-style.js';
import {DealStageBadge, DealStageSelect} from './deal-stage-badge.jsx';
import {BoardColumnTools, useBoardColumnTools} from './board-column-tools.jsx';

export const dealProfileScope = (data=window.tenantProfileSnapshot||{}) => JSON.stringify([data.member,data.capabilities,data.role_permissions,Array.isArray(data.integrations)?data.integrations.map(({updated_at,...binding})=>binding):data.integrations]);

const copy = {
  az:{board:'Kanban',table:'Cədvəl',move:'Mərhələni dəyiş',open:'Aç',edit:'Redaktə et',empty:'Sövdələşmə yoxdur',saving:'Saxlanılır…',error:'Dəyişiklik saxlanmadı. Siyahını yeniləyin.',drag:'Daşımaq üçün tutun'},
  ru:{board:'Канбан',table:'Таблица',move:'Изменить этап',open:'Открыть',edit:'Редактировать',empty:'Нет сделок',saving:'Сохраняем…',error:'Изменение не сохранено. Обновите список.',drag:'Удерживайте для переноса'},
  en:{board:'Kanban',table:'Table',move:'Change stage',open:'Open',edit:'Edit',empty:'No deals',saving:'Saving…',error:'Change not saved. Refresh the list.',drag:'Hold to move'},
};
export function NativeDealBoard({rows=[], settings={}}) {
  const c=copy[document.documentElement.lang]||copy.az;
  const columnTools=useBoardColumnTools('native',settings.onColumnsSaved);
  const cardActivation=useDealCardActivation(settings.onOpen);
  const [mode,setMode]=useState('board'), [items,setItems]=useState(rows), [pending,setPending]=useState(''), [error,setError]=useState('');
  const latestRows=useRef(rows); latestRows.current=rows;
  const alive=useRef(true), generation=useRef(0), busy=useRef(false), drag=useRef(null), footprint=useRef(null);
  const identity=`${settings.tenantId}:${settings.userId}`;
  useEffect(()=>{setItems(old=>rows.map(row=>pending===String(row.id)?(old.find(item=>item.id===row.id)||row):row));},[rows]);
  useEffect(()=>{alive.current=true;const clear=()=>{generation.current++;busy.current=false;drag.current=null;setPending('');setItems([]);};let scope=dealProfileScope();const changed=event=>{const next=dealProfileScope(event.detail||{});if(!event.detail?.member||next!==scope){scope=next;clear();}};document.addEventListener('tenant-profile',changed);document.addEventListener('tenant-auth-invalid',clear);return()=>{alive.current=false;clear();document.removeEventListener('tenant-profile',changed);document.removeEventListener('tenant-auth-invalid',clear);};},[identity]);
  const terminal=window.tenantNativeDealOutcome;
  const outcome=settings.outcome||'open';
  const workflows=terminal.orderedWorkflows(settings.workflows||[]).map(stage=>({...stage,stage_name:terminal.stageLabel(stage,document.documentElement.lang)}));
  const boardItems=items.filter(row=>terminal.rowMatches(row,outcome)&&terminal.columnMatches(workflows.find(stage=>
    String(stage.pipeline_id)===String(row.pipeline_id)&&String(stage.stage_id)===String(row.stage_id)),outcome));
  const canMove=row=>settings.canUpdate===true && row.actions?.update===true && !!row.updated_at && targets(row).length>0 && !pending;
  const targets=row=>workflows.filter(w=>String(w.pipeline_id)===String(row.pipeline_id));
  const move=async(row,stage)=>{
    if(busy.current||!canMove(row)||String(row.stage_id)===String(stage)||!targets(row).some(w=>String(w.stage_id)===String(stage)))return;
    const token=generation.current, previousItems=items, sourceRows=latestRows.current;busy.current=true;setPending(String(row.id));setError('');
    setItems(value=>value.map(r=>r.id===row.id?{...r,stage_id:stage}:r));
    try {
      const result=await settings.onMove(row,stage);
      if(!alive.current||generation.current!==token)return;
      setItems(value=>value.map(r=>r.id===row.id?{...r,...result}:r));
    } catch(e) {if(alive.current&&generation.current===token){setItems(latestRows.current===sourceRows?previousItems:latestRows.current);setError(e.message||c.error);}}
    finally {if(alive.current&&generation.current===token){busy.current=false;setPending('');}}
  };
  const groups=workflows.filter(w=>terminal.columnMatches(w,outcome)).map(w=>({...w,rows:boardItems.filter(r=>String(r.pipeline_id)===String(w.pipeline_id)&&String(r.stage_id)===String(w.stage_id))}));
  for(const row of boardItems){const group=groups.find(g=>String(g.pipeline_id)===String(row.pipeline_id)&&String(g.stage_id)===String(row.stage_id));if(!group)groups.push({pipeline_id:row.pipeline_id,stage_id:row.stage_id,pipeline_name:row.pipeline_id,stage_name:row.stage_id,rows:[row]});else if(!group.rows.some(r=>r.id===row.id))group.rows.push(row);}
  const appearance=g=>stageStyle(g.color || g.stage_color, Math.max(0,workflows.filter(w=>String(w.pipeline_id)===String(g.pipeline_id)).findIndex(w=>String(w.stage_id)===String(g.stage_id))));
  const stageFor=row=>groups.find(g=>String(g.pipeline_id)===String(row.pipeline_id)&&String(g.stage_id)===String(row.stage_id));
  const clearDrag=()=>{drag.current=null;footprint.current=null;};
  const nativeDrop=(board,event)=>{
    const row=drag.current,col=kanbanDropColumn(board,'[data-native-stage]',event,footprint.current);
    if(!row||!canMove(row)||!col||col.dataset.nativePipeline!==String(row.pipeline_id)||col.dataset.nativeStage===String(row.stage_id))return null;
    return {row,stage:col.dataset.nativeStage};
  };
  const card=row=><article key={row.id} data-native-deal-card={row.id} {...cardActivation(row.id)} aria-label={row.title} aria-busy={pending===String(row.id)} draggable={canMove(row)} onDragStart={e=>{if(!canMove(row)){e.preventDefault();return;}drag.current=row;footprint.current=cardDragFootprint(e,e.currentTarget);e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',String(row.id));}} onDragEnd={clearDrag} style={{cursor:settings.onOpen?'pointer':undefined,background:'var(--card,#fff)',border:'1px solid var(--line,#ddd)',borderRadius:12,padding:12,marginTop:8}}>
    <strong>{row.title}</strong><CompanyPriorityBadge companies={row.new_companies}/><p>{row.contact_name||''}</p>
    <div style={{display:'flex',gap:8,flexWrap:'wrap'}}><button className="outline" onClick={()=>(settings.onDetail||settings.onOpen)?.(row.id)}>{c.open}</button>{canMove(row)&&<button className="outline" onClick={()=>settings.onEdit?.(row.id)}>{c.edit}</button>}</div>
    {mode==='table'&&!(settings.canUpdate===true&&row.actions?.update===true)&&<div><DealStageBadge name={String(stageFor(row)?.stage_name || row.stage_id)} appearance={appearance(stageFor(row) || row)}/></div>}
    {settings.canUpdate===true&&row.actions?.update===true&&<label style={{display:'block',marginTop:8}}>{c.move}<DealStageSelect appearance={appearance(stageFor(row) || row)} aria-label={`${c.move}: ${row.title}`} disabled={!canMove(row)} value={row.stage_id} onChange={e=>move(row,e.target.value)} >{targets(row).map(w=><option key={w.stage_id} value={w.stage_id}>{w.stage_name}</option>)}</DealStageSelect></label>}
    {canMove(row)&&<button className="outline" aria-label={`${c.drag}: ${row.title}`} style={{touchAction:'none',minHeight:44,marginTop:8}} onPointerDown={e=>{if(e.pointerType==='mouse')return;drag.current=row;footprint.current=cardDragFootprint(e,e.currentTarget.closest('[data-native-deal-card]'));e.currentTarget.setPointerCapture(e.pointerId);}} onPointerUp={e=>{if(e.pointerType==='mouse')return;const target=nativeDrop(e.currentTarget.closest('[data-deal-kanban]'),e);clearDrag();if(target)void move(target.row,target.stage);}} onPointerCancel={clearDrag}>{c.drag}</button>}
    {pending===String(row.id)&&<p role="status">{c.saving}</p>}
  </article>;
  return <section data-native-deal-board=""><div role="group" style={{display:'flex',gap:8}}>{['board','table'].map(m=><button key={m} className="outline" aria-pressed={mode===m} onClick={()=>setMode(m)}>{c[m]}</button>)}</div>{error&&<p role="alert">{error}</p>}{columnTools.error&&<p role="alert">{columnTools.error}</p>}{!boardItems.length&&<p>{c.empty}</p>}{mode==='table'?boardItems.map(card):<div data-deal-kanban="" style={{display:'flex',overflowX:'auto',gap:16,alignItems:'stretch',minHeight:'min(50dvh, 360px)'}}
  onDragOver={e=>{if(nativeDrop(e.currentTarget,e)){e.preventDefault();e.dataTransfer.dropEffect='move';}}}
  onDrop={e=>{if(!drag.current)return;const target=nativeDrop(e.currentTarget,e);clearDrag();if(target){e.preventDefault();void move(target.row,target.stage);}}}>{groups.map((g,index)=><section key={`${g.pipeline_id}:${g.stage_id}`} data-native-stage={g.stage_id} data-native-pipeline={g.pipeline_id} {...(!terminal.finalOutcome(g)&&(g.can_manage_columns===true||g.can_edit_stage_layout===true)?columnTools.dropProps(g.pipeline_id,g.stage_id):{})} style={{flex:'0 0 280px',maxWidth:'82vw',minHeight:150,padding:8}}><div data-deal-stage-header="" style={{borderBottom:`2px solid ${appearance(g).color}`,paddingBottom:12,marginBottom:12,overflowWrap:"anywhere"}}><div style={{display:'flex',alignItems:'start',justifyContent:'space-between',gap:8}}><div><small>{g.pipeline_name}</small><h3>{g.stage_name} · {g.rows.length}</h3></div>
       <BoardColumnTools tools={columnTools} pipeline={{pipeline_id:g.pipeline_id,name:g.pipeline_name,can_manage_columns:g.can_manage_columns}}
         stage={{stage_id:g.stage_id,name:g.stage_name,color:g.color||g.stage_color,can_edit_stage_layout:g.can_edit_stage_layout===true,system_final:g.system_final===true}} appearance={appearance(g)} source="native"
         previous={groups.slice(0,index).filter(x=>!terminal.finalOutcome(x)&&x.pipeline_id===g.pipeline_id&&(g.can_manage_columns||x.can_edit_stage_layout)).at(-1)?.stage_id}
         next={groups.slice(index+1).find(x=>!terminal.finalOutcome(x)&&x.pipeline_id===g.pipeline_id&&(g.can_manage_columns||x.can_edit_stage_layout))?.stage_id}/></div></div>{g.rows.map(card)}</section>)}</div>}</section>;
}
