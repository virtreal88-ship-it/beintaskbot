/* SaaS push only: no caching, no legacy handlers, no private task text. */
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
function allowedTarget(value){
  try{
    const url=new URL(value||'/app',self.location.origin);
    if(url.origin!==self.location.origin||url.pathname!=='/app')return '/app';
    const view=url.searchParams.get('view')||'';
    if(view==='linear'){
      const alert=url.searchParams.get('risk_alert_id');
      if(alert&&/^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(alert)
        &&[...url.searchParams.keys()].every(key=>['view','risk_alert_id'].includes(key)))return '/app?view=linear&risk_alert_id='+encodeURIComponent(alert);
      if(!alert&&[...url.searchParams.keys()].every(key=>key==='view'))return '/app?view=linear';
      return '/app';
    }
    if(['tasks','customers','hot_orders','approvals'].includes(view))return url.pathname+url.search;
    const provider=url.searchParams.get('provider')||'';
    const channel=url.searchParams.get('channel_id')||'',lead=url.searchParams.get('lead_id')||'',conversation=url.searchParams.get('conversation_id')||'';
    if(view==='dialogs'&&url.searchParams.get('open_dialog')==='1'&&/^\d{1,20}$/.test(lead)
      &&(provider==='connect'&&/^[0-9a-f-]{36}$/i.test(channel)&&conversation
        ||provider==='kommo'&&channel&&channel.length<=160)
      &&conversation.length<=220&&!/[\u0000-\u001f\u007f]/.test(channel+conversation)){
      const query=new URLSearchParams({view,open_dialog:'1',provider,channel_id:channel,lead_id:lead,conversation_id:conversation});
      return '/app?'+query;
    }
  }catch{}
  return '/app';
}

const messageId=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const audienceKey=/^[0-9a-f]{64}$/;
const receiptLifetime=15*60*1000;
let audienceVersion=0;

async function resolveNotice(data){
  try{
    const response=await fetch('/api/platform/push/notice',{
      method:'POST',credentials:'same-origin',cache:'no-store',
      headers:{'Content-Type':'application/json'},body:JSON.stringify(data)
    });
    return response.ok?(await response.json()).notice:null;
  }catch{return null;}
}

function incomingReceipts(id,release=false){
  // A transaction shared by every tab and service worker instance elects one
  // display attempt for each saved message. Keep only a bounded recent set.
  return new Promise((resolve,reject)=>{
    const open=indexedDB.open('beintaskbot-push-receipts',1);
    open.onupgradeneeded=()=>open.result.createObjectStore('recent');
    open.onerror=()=>reject(open.error);
    open.onsuccess=()=>{
      const db=open.result,tx=db.transaction('recent','readwrite'),store=tx.objectStore('recent'),read=store.get('receipts');
      let claimed=false;
      read.onsuccess=()=>{
        const now=Date.now(),recent=(read.result||[]).filter(item=>item.at>now-receiptLifetime);
        if(release){
          store.put(recent.filter(item=>item.id!==id),'receipts');
        }else if(!recent.some(item=>item.id===id)){
          claimed=true;
          store.put([...recent.slice(-999),{id,at:now}],'receipts');
        }
      };
      tx.oncomplete=()=>{db.close();resolve(claimed);};
      tx.onabort=()=>{db.close();reject(tx.error);};
    };
  });
}

async function displayIncoming(id,proof){
  if(!messageId.test(id||''))return;
  id=id.toLowerCase();
  const version=audienceVersion,notice=await resolveNotice({message_id:id,...proof});
  if(!notice?.scope||version!==audienceVersion)return;
  if(!await incomingReceipts(id).catch(()=>false))return;
  if(version!==audienceVersion){
    await incomingReceipts(id,true).catch(()=>{});
    return;
  }
  try{
    await self.registration.showNotification('CRM Smart Assistant',{
      body:'Yeni mesaj var. Kabinetdə yoxlayın.',tag:'crm-message-'+id,renotify:false,
      data:{message_id:id,scope:notice.scope}
    });
  }catch{await incomingReceipts(id,true).catch(()=>{});}
}

self.addEventListener('message',event=>{
  let path;
  try{
    const client=new URL(event.source.url);
    if(client.origin!==self.location.origin)return;
    path=client.pathname;
  }catch{return;}
  const data=event.data||{},app=['/app','/app/'].includes(path);
  if(data.type==='crm-incoming-check'&&app&&typeof data.scope==='string'){
    event.waitUntil(displayIncoming(data.message_id,{scope:data.scope}));
  }else if(data.type==='crm-push-signout'&&(app||['/login','/connector/login','/register'].includes(path))){
    audienceVersion++;
    event.waitUntil(self.registration.getNotifications().then(items=>items.forEach(item=>item.close())));
  }
});

async function displayPush(payload){
  if(!audienceKey.test(payload?.audience||''))return;
  const version=audienceVersion;
  const {kind,event: eventKey,audience}=payload;
  if(kind==='crm_notice'&&eventKey==='incoming_message'){
    await displayIncoming(payload.notification_id,{audience});
    return;
  }
  const notice=await resolveNotice({audience});
  if(!notice||version!==audienceVersion)return;
  const data={scope:notice.scope,audience};
  if(kind==='crm_notice'){
    const task=['task_assigned','task_overdue'].includes(eventKey);
    await self.registration.showNotification('CRM Smart Assistant',{
      body:task?'Tapşırıq üzrə yenilik var. Kabinetdə yoxlayın.':'Yeni mesaj və ya sövdələşmə var. Kabinetdə yoxlayın.',
      tag:task?'crm-task-notice':'crm-notice',data:{...data,url:task?'/app?view=tasks':allowedTarget(payload.url)}
    });
    return;
  }
  const linear=kind==='linear',risk=kind==='risk_alert',hot=kind==='hot_order',review=['hot_order_review','hot_order_decided'].includes(kind);
  const task=kind==='task_decided',deal=kind==='deal_approval';
  await self.registration.showNotification('CRM Smart Assistant',{
    body:risk ? 'Tapşırıq üzrə yoxlanmalı siqnal var. Kabinetdə yoxlayın.' : linear ? 'Linear tapşırığının statusu dəyişib. Kabinetdə yoxlayın.' : review ? 'İsti sifariş üzrə yenilik var. Kabinetdə yoxlayın.' : hot ? 'Yeni isti sifariş var. Kabinetdə yoxlayın.' : 'Yeni tapşırıq təsdiq sorğusu. Kabinetdə yoxlayın.',
    tag:risk ? 'crm-proactive-risk' : linear ? 'crm-linear' : hot||review ? 'crm-hot-order' : 'crm-task-approval',
    data:{...data,url:risk ? allowedTarget(payload.url) : linear ? '/app?view=linear' : kind==='hot_order_review' ? '/app?view=approvals' : hot||review ? '/app?view=hot_orders' : task||deal ? allowedTarget(payload.url) : '/app'}
  });
}

self.addEventListener('push',event=>{
  let payload;try{payload=event.data?.json();}catch{return;}
  if(payload)event.waitUntil(displayPush(payload).catch(()=>{}));
});

self.addEventListener('notificationclick',event=>{
  const data=event.notification.data||{};
  event.notification.close();
  event.waitUntil((async()=>{
    if(data.message_id&&data.scope){
      const notice=await resolveNotice({message_id:data.message_id,scope:data.scope,click:true});
      if(notice?.url)await self.clients.openWindow(allowedTarget(notice.url));
    }else if(data.audience&&data.scope){
      const notice=await resolveNotice({audience:data.audience,scope:data.scope,click:true});
      if(notice)await self.clients.openWindow(allowedTarget(data.url));
    }else{
      // An existing notice from an older worker can only open the CRM shell.
      await self.clients.openWindow('/app');
    }
  })());
});
