/* Group already-authorized comment rows by their native publication ID. */
(()=>{
  const text=()=>({
    ru:['Без названия','Открыть публикацию'],az:['Başlıqsız','Paylaşımı aç'],en:['Untitled','Open publication']
  }[window.tenantI18n?.language]||['Untitled','Open publication']);
  const retryText={ru:'Повторить',az:'Təkrar yoxla',en:'Retry'};
  window.tenantCommentRefresh=(signal,refresh)=>{
    const retry=document.createElement('button');
    retry.type='button';retry.className='outline';retry.hidden=true;
    retry.textContent=retryText[window.tenantI18n?.language]||retryText.az;
    let pending=false, timer;
    async function run(){
      if(signal.aborted||pending)return;
      pending=true;retry.disabled=true;
      try{retry.hidden=await refresh()!==false;}
      finally{pending=false;retry.disabled=false;}
    }
    function schedule(){
      clearInterval(timer);
      if(document.hidden||signal.aborted)return;
      void run();
      timer=setInterval(run,5*60*1000);
    }
    retry.onclick=run;
    document.addEventListener('visibilitychange',schedule,{signal});
    signal.addEventListener('abort',()=>clearInterval(timer),{once:true});
    schedule();
    return {retry,fail:()=>{retry.hidden=false;}};
  };
  window.tenantPublicationHeading=(heading,caption,url)=>{
    let trigger=heading.querySelector('.operator-publication-caption-trigger');
    let preview=heading.querySelector('.operator-publication-caption-preview');
    if(!trigger){
      const wrapper=document.createElement('span');wrapper.className='operator-publication-caption-control';
      trigger=document.createElement('button');trigger.type='button';trigger.className='operator-publication-caption-trigger';
      trigger.setAttribute('aria-expanded','false');
      const labels={ru:'Текст публикации',az:'Paylaşımın mətni',en:'Publication caption'};
      trigger.setAttribute('aria-label',labels[window.tenantI18n?.language]||labels.en);
      preview=document.createElement('span');preview.className='operator-publication-caption-preview';
      preview.dataset.publicationCaption='';
      const dismiss=()=>{
        trigger.setAttribute('aria-expanded','false');
        wrapper.dataset.captionDismissed='';
      };
      trigger.onclick=()=>{
        if(trigger.getAttribute('aria-expanded')==='true')dismiss();
        else{delete wrapper.dataset.captionDismissed;trigger.setAttribute('aria-expanded','true');}
      };
      wrapper.onpointerleave=()=>delete wrapper.dataset.captionDismissed;
      wrapper.onfocusout=event=>{
        if(!wrapper.contains(event.relatedTarget))dismiss();
      };
      wrapper.onkeydown=event=>{
        if(event.key==='Escape'){dismiss();trigger.focus();}
      };
      wrapper.append(trigger,preview);heading.replaceChildren(wrapper);
    }
    if(preview.textContent===caption&&(preview.querySelector('a')?.getAttribute('href')||'')===(url||''))return;
    trigger.textContent=caption;
    trigger.setAttribute('aria-expanded','false');
    if(!url){preview.textContent=caption;return;}
    const link=document.createElement('a');link.href=url;link.target='_blank';
    link.rel='noopener noreferrer';link.textContent=caption;preview.replaceChildren(link);
  };
  window.tenantCommentPublications=({panel,body,identify,render,ownerJournal=false})=>{
    const groups=new Map(),heading=document.createElement('h3'),list=document.createElement('div');
    const head=document.createElement('header');head.className='operator-publication-head';head.hidden=true;
    head.append(heading);panel.detail.prepend(head);panel.list.append(list);
    const headingMenu=document.createElement('details');
    if(ownerJournal){
      const button=document.createElement('summary'), note=document.createElement('p');
      const copy={
        ru:['Журнал ИИ','Для публичных комментариев журнал ИИ пока не ведётся. Журнал личной переписки доступен в самом диалоге.'],
        az:['AI jurnalı','Açıq şərhlər üçün AI jurnalı hələ aparılmır. Şəxsi yazışma jurnalı dialoqda mövcuddur.'],
        en:['AI journal','Public comments do not yet have an AI journal. For private messages, open the conversation.']
      }[window.tenantI18n?.language]||['AI journal','Public comments do not yet have an AI journal.'];
      button.textContent='⋯';button.setAttribute('aria-label',copy[0]);button.title=copy[0];note.textContent=copy[1];
      headingMenu.className='operator-more-actions';headingMenu.hidden=true;
      headingMenu.append(button,note);heading.after(headingMenu);
    }
    let selected=null;
    function showCaption(group){
      window.tenantPublicationHeading(heading,group.caption||group.title,group.url);
    }
    function updateCaption(item,group){
      if(typeof item.caption==='string'&&item.caption.trim())group.caption=item.caption.trim();
      if(typeof item.title==='string'&&item.title.trim()){
        group.title=item.title.trim();
        group.button.firstElementChild.textContent=group.title;
      }
      if(item.url)group.url=item.url;
      if(selected===item.id)showCaption(group);
    }
    function choose(id,focus=false){
      const group=groups.get(id);if(!group)return;
      if(selected!==id)panel.footer?.replaceChildren();
      selected=id;head.hidden=false;showCaption(group);headingMenu.hidden=false;headingMenu.open=false;
      for(const [key,item] of groups)item.button.setAttribute('aria-pressed',String(key===id));
      body.replaceChildren(group.contents);panel.select({focus,key:id});
    }
    let restoreId=null;
    panel.bindRestore?.(id=>{restoreId=id;if(groups.has(id)){restoreId=null;choose(id);}});
    function clear(){
      for(const group of groups.values())group.contents.replaceChildren();
      groups.clear();list.replaceChildren();body.replaceChildren();panel.footer?.replaceChildren();head.hidden=true;heading.replaceChildren();headingMenu.hidden=true;headingMenu.open=false;
    }
    return {
      update(rows,{append=false,metadataRows=[]}={}){
        const prior=selected;if(!append)clear();
        for(const row of rows){
          const item=identify(row);
          if(!item||typeof item.id!=='string'||!/^[0-9]{1,32}$/.test(item.id))continue;
          let group=groups.get(item.id);
          if(!group){
            const title=typeof item.title==='string'&&item.title.trim()||text()[0];
            const button=document.createElement('button');button.type='button';button.className='operator-row';
            const name=document.createElement('span');name.className='operator-publication-name';name.textContent=title;button.append(name);panel.markPublication?.(button);button.setAttribute('aria-pressed','false');
            button.onclick=()=>choose(item.id,true);
            const contents=document.createElement('div');group={button,contents,title,caption:typeof item.caption==='string'?item.caption.trim():'',url:item.url};
            groups.set(item.id,group);list.append(button);
          }else updateCaption(item,group);
          group.contents.append(render(row));
        }
        for(const row of metadataRows){
          const item=identify(row),group=item&&groups.get(item.id);
          if(group)updateCaption(item,group);
        }
        const candidate=groups.has(prior)?prior:groups.keys().next().value;
        if(restoreId&&groups.has(restoreId)){const id=restoreId;restoreId=null;choose(id);}
        else if(candidate&&(!append||!selected))choose(candidate);
        return groups.size;
      },
      clear,
    };
  };
})();
