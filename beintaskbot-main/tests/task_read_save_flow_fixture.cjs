/* HTTP-boundary fixtures for the current /app inline and standalone controllers. */
const fs=require('node:fs'),path=require('node:path');
const root=path.join(__dirname,'..'),docs=path.join(root,'docs');
function appHtml({includeContacts=false}={}){const names=['tenant-operator-i18n.js','tenant-request-coordinator.js','tenant-view-demand.js','tenant-task-flow.js','tenant-tasks.js','tenant-task-completion.js'];if(includeContacts)names.push('tenant-contacts-directory.js','tenant-crm-save-receipt.js');return fs.readFileSync(path.join(docs,'tenant-app.html'),'utf8').replace(/<script\b[^>]*src="([^"]+)"[^>]*><\/script>/gi,(tag,url)=>{const name=path.basename(url);return names.includes(name)?'<script>'+fs.readFileSync(path.join(docs,name),'utf8').replace(/<\/script/gi,'<\\/script')+'</script>':'';});}
function installFixture(config={}){
  const A='00000000-0000-0000-0000-000000000101',B='00000000-0000-0000-0000-000000000102',deal='00000000-0000-0000-0000-000000000201',task='00000000-0000-0000-0000-000000000301';
  const initial={id:task,source:'native',deal_id:deal,deal_title:'Sales deal',contact_name:'Client A',form_contact_name:'Client A',contact_phone:'+994501234567',text:'PRIVATE task A',responsible_id:22,responsible_name:'Eligible employee',due_at:'2031-01-01T06:00:00+00:00',status:'open',created_by:11,created_by_name:'Original author',updated_at:'2026-11-03T00:00:00+00:00'};
  const profile={success:true,member:{tenant_id:A,telegram_id:11,display_name:'Task author',role:config.manager?'manager':'owner',active:true,permissions:['tasks'],workflow:{}},capabilities:{modules:{tasks:true}},role_permissions:{}};
  if(config.reviewerActor!==undefined)profile.member.telegram_id=config.reviewerActor;
  if(config.verifiedReviewer===true)profile.capabilities.moderation_reviewer=true;
  const f=window.taskFlowFixture={A,B,deal,task,profile,calls:[],native:config.native||(config.empty?[]:[initial]),kommo:config.kommo||(config.empty?[]:[{source:'kommo',id:'9007199254740993',kommo_task_id:'9007199254740993',text:'Saved external task',status:'open',completed:false,due_at:null}]),commands:config.commands||{},pending:[],hold:null,rawWrite:null,saveStatus:null,readErrors:{},externalState:'created',confirmations:0};
  if(config.nativeOnly){profile.capabilities.modules.tasks=false;profile.member.permissions=['tasks:view','tasks:create','tasks:update'];}
  if(config.manager)initial.responsible_id=11;
  f.flags=['native','kommo'].map(source=>({source,view:true,create:true,update:source==='native',complete:true,archive:source==='native',sync:source==='kommo'}));if(config.nativeOnly)Object.assign(f.flags[1],{view:false,create:false,update:false,complete:false,archive:false,sync:false});
  const taskPreference={source:config.taskSource||'native',status:'open'};
  for(const [key,value] of Object.entries(config.storage||{}))sessionStorage.setItem(key,value);
  window.confirm=()=>{f.confirmations++;return true;};window.alert=()=>{};window.scrollTo=()=>{};if(!Element.prototype.scrollIntoView)Element.prototype.scrollIntoView=function(){};
  const response=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'Content-Type':'application/json'}}),success=data=>response({success:true,...data});
  window.fetch=async(input,options={})=>{
    const url=new URL(String(input),location.href),method=options.method||'GET',body=options.body?JSON.parse(options.body):null;f.calls.push({path:url.pathname,url:url.pathname+url.search,method,body});
    const pair=body?.expected_tenant_id?body:Object.fromEntries(url.searchParams),mismatch=pair.expected_tenant_id&&pair.expected_tenant_id!==f.profile.member.tenant_id||pair.expected_user_id&&pair.expected_user_id!==String(f.profile.member.telegram_id);
    if(method==='GET'&&(url.searchParams.has('task_id')||url.searchParams.has('linked_from')))f.lastDetailSignal=options.signal;
    if(url.pathname==='/api/platform/me')return success(JSON.parse(JSON.stringify(f.profile)));
    if(mismatch)return response({success:false,error:'task_context_changed'},409);
    if(url.pathname==='/api/platform/crm/task-view-preferences'){
      if(method==='POST')Object.assign(taskPreference,body);
      return success(taskPreference);
    }
    if(method==='POST'&&f.dropNextWrite){f.dropNextWrite=false;throw new TypeError('Connection lost before delivery');}
    let result;
    if(url.pathname==='/api/platform/crm/tasks/deal-binding'){
      const source=url.searchParams.get('source'), row=f[source]?.find(item=>item.id===url.searchParams.get('task_id'));
      if(!row?.task_deal_binding?.editable)return response({success:false},403);
      const target={source:'native',id:deal,name:'Sales fixture'};
      if(method==='GET')return success({items:target.name.toLowerCase().includes((url.searchParams.get('q')||'').toLowerCase())?[target]:[]});
      if(method==='PUT'&&body.revision===row.task_deal_binding.revision){
        row.task_deal_binding={editable:true,linked:Boolean(body.deal),link:body.deal?target:null,revision:body.revision+'x'};
        return success({binding:row.task_deal_binding});
      }
      return response({success:false},409);
    }
    if(url.pathname==='/api/platform/crm/tasks'&&url.searchParams.get('flow')==='1'&&method==='GET'){
      const source=url.searchParams.get('source'),items=f[source];if(f.readErrors[source])return response({success:false,error:'task_unavailable'},503);if(!f.flags.find(row=>row.source===source)?.view)return response({success:false,error:'task_forbidden'},403);
      result={source,sources:f.flags,shown:items.length,limit:source==='native'?100:200,has_more:config.hasMore===true,scope:'tenant',state:items.length?'ready':'empty'};
      if(url.searchParams.has('request_id')){const request=url.searchParams.get('request_id');result.command=f.commands[request]||{source,request_id:request,state:'not_confirmed',task_id:null,task:null,cache_state:'not_applicable'};}
      else if(url.searchParams.has('task_id')){
        result.task=items.find(row=>row.id===url.searchParams.get('task_id'));
        if(!result.task)return response({success:false,error:'task_not_found'},404);
        if(url.searchParams.get('filter_match')==='1'){
          const status=url.searchParams.get('match_status')||'all', needle=(url.searchParams.get('match_search')||'').toLowerCase();
          result.matches_filters=(status==='all'||result.task.status===status)&&result.task.text.toLowerCase().includes(needle);
          if(f.transformFilterMatch)result=f.transformFilterMatch(result);
        }
      }
      else if (config.pageSize) {
        const status=url.searchParams.get('status')||'all', offset=Number(url.searchParams.get('offset')||0);
        const needle=(url.searchParams.get('search')||'').toLowerCase();
        const matches=items.filter(row=>(status==='all'||row.status===status)&&row.text.toLowerCase().includes(needle));
        result.tasks=matches.slice(offset,offset+config.pageSize);
        result.has_more=offset+config.pageSize<matches.length;
        result.next_offset=result.has_more?offset+config.pageSize:null;
        result.shown=result.tasks.length;
      } else result.tasks=items;
    }else if(url.pathname==='/api/platform/crm/tasks/options')result={executors:[{id:'11',name:'Owner',pipelines:[{pipeline_id:10,name:'Personal pipeline'}]},{id:'22',name:'No pipeline employee',pipelines:[]}],deals:[{id:'7',name:'Saved lead'}]};
    else if(url.pathname==='/api/platform/crm/tasks'&&method==='POST'){
      const existing=f.commands[body.request_id],row={source:'kommo',id:'9',text:body.text,status:'open',completed:false,due_at:body.due_at};
      result={command:existing||{source:'kommo',request_id:body.request_id,state:f.externalState,task_id:f.externalState==='created'?'9':null,task:f.externalState==='created'?row:null,cache_state:f.externalState==='created'?'available':'not_applicable'}};f.commands[body.request_id]=result.command;if(result.command.state==='created'&&!f.kommo.some(value=>value.id==='9'))f.kommo.push(row);
    }else if(url.pathname==='/api/platform/crm/tasks/complete'&&method==='POST'){result=f.completeReceipt||{task_id:body.task_id,completed:true};if(result.completed&&String(result.task_id)===String(body.task_id)){const row=f.kommo.find(value=>value.id===String(body.task_id));if(row){row.completed=true;row.status='completed';}}
    }else if(url.pathname.startsWith('/api/platform/crm/native/tasks')){
      if(url.searchParams.get('options')==='1'&&f.optionsError)return response({success:false,error:f.optionsError.error},f.optionsError.status);
      if(url.searchParams.get('options')==='1')result={deals:[{id:deal,title:'Sales deal',contact_name:'Client A',contact_phone:'+994501234567'}],members:config.reviewerActor<0?[{telegram_id:config.reviewerOptionActor??config.reviewerActor,display_name:'Marketplace reviewer'}]:config.manager?[{telegram_id:11,display_name:'Manager'}]:[{telegram_id:11,display_name:'Owner'},{telegram_id:22,display_name:'Eligible employee'}],selected_deal_id:url.searchParams.get('deal_id')||(url.searchParams.get('task_id')?f.native.find(row=>row.id===url.searchParams.get('task_id'))?.deal_id??null:null),assignment:{scope:config.manager?'self':'tenant',criterion:'active_tasks_view_update',status:'ready',can_manage_employees:false,settings_available:false}};
      else if(method==='GET'&&url.searchParams.get('linked_kind')==='deal')result={document:{kind:'deal',title:'Scoped Deal',description:'One exact record'}};
      else if(method==='GET'&&url.searchParams.has('linked_from')&&url.pathname.endsWith('/'+task))
        result={task:{id:task,source:'native',text:'Scoped Task',status:'open',ordinary_task_read:false}};
      else if(method==='GET'&&url.pathname.endsWith('/'+task))result={task:f.native.find(row=>row.id===task)};
      else if(method==='GET')result={tasks:f.native};
      else {if(f.saveStatus)return response({success:false,error:f.saveStatus.code},f.saveStatus.status);let row=f.native.find(value=>url.pathname.endsWith('/'+value.id));if(row&&body.expected_updated_at!==undefined&&body.expected_updated_at!==row.updated_at)return response({success:false,error:'task_conflict'},409);if(!row){row=f.native.find(value=>value.request_id===body.request_id);if(!row){row={...initial,...body,created_by:f.profile.member.telegram_id,id:f.native.some(item=>item.id===task)?crypto.randomUUID():task,request_id:body.request_id,text:body.text.trim(),source:'native',updated_at:'2026-11-03T01:00:00+00:00'};f.native.push(row);}f.commands[body.request_id]={source:'native',request_id:body.request_id,state:'created',task_id:task,task:row,cache_state:'available'};}else if(body.action==='archive')f.native=f.native.filter(value=>value!==row);else{Object.assign(row,body);if(body.action==='complete')row.status='completed';if(body.action==='reopen')row.status='open';row.updated_at='2026-11-03T01:00:00+00:00';}result=body.action==='archive'?{archived:true}:{task:row};}
    }else if(url.pathname==='/api/platform/crm/tasks')result={tasks:[]};
    else if(url.pathname==='/api/platform/crm/deals')result={deals:[]};
    else result={companies:[],data:[],deals:[],tasks:[],workflows:[],members:[],integrations:[],access_requests:[]};
    let data=JSON.parse(JSON.stringify({success:true,...result}));
    if(method==='POST'&&f.transformWrite)data=f.transformWrite(data);
    if(method==='POST'&&f.rawWrite!==null){const raw=f.rawWrite;f.rawWrite=null;return new Response(raw,{status:200,headers:{'Content-Type':'application/json'}});}
    if(f.hold&&f.hold(url,method)){f.hold=null;return {ok:true,status:200,json:()=>new Promise(resolve=>f.pending.push(()=>resolve(data)))};}
    return response(data);
  };
}
module.exports={appHtml,installFixture};
