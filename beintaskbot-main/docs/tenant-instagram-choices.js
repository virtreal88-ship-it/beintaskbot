/* Instagram choices share the text composer, draft identity and send receipt. */
(()=>{
  'use strict';
  const words={
    ru:{edit:'Добавить кнопки к сообщению',quick:'Быстрые ответы',buttons:'Кнопки',reply:'Ответ',link:'Ссылка',title:'Текст кнопки',url:'Адрес HTTPS',add:'Добавить вариант',remove:'Удалить вариант',clear:'Убрать кнопки',mobile:'Быстрые ответы видны в мобильном приложении Instagram.',invalid:'Проверьте текст кнопок (до 20 символов) и ссылки HTTPS.',length:'Текст сообщения с кнопками может содержать до 640 символов.',quote:'Уберите цитату или кнопки перед отправкой.'},
    az:{edit:'Mesaja düymələr əlavə et',quick:'Sürətli cavablar',buttons:'Düymələr',reply:'Cavab',link:'Keçid',title:'Düymə mətni',url:'HTTPS ünvanı',add:'Variant əlavə et',remove:'Variantı sil',clear:'Düymələri sil',mobile:'Sürətli cavablar Instagram mobil tətbiqində görünür.',invalid:'Düymə mətnlərini (20 simvoladək) və HTTPS keçidlərini yoxlayın.',length:'Düyməli mesaj mətni 640 simvoldan çox ola bilməz.',quote:'Göndərməzdən əvvəl sitatı və ya düymələri silin.'},
    en:{edit:'Add message buttons',quick:'Quick replies',buttons:'Buttons',reply:'Reply',link:'Link',title:'Button text',url:'HTTPS URL',add:'Add option',remove:'Remove option',clear:'Remove buttons',mobile:'Quick replies appear in the Instagram mobile app.',invalid:'Check button labels (up to 20 characters) and HTTPS links.',length:'Button template text can contain up to 640 characters.',quote:'Remove the quote or the buttons before sending.'}
  };
  const node=(tag,text)=>{const el=document.createElement(tag);if(text)el.textContent=text;if(tag==='button')el.type='button';return el;};
  const labeled=(input,label)=>{input.setAttribute('aria-label',label);input.placeholder=label;return input;};
  const style=node('style');
  style.textContent=`
    [data-ig-choice-editor]{max-height:min(32vh,16rem);overflow:auto;padding:0 4px 4px;min-width:0}
    [data-ig-choice-editor][hidden]{display:none!important}
    [data-ig-choice-editor] summary{cursor:pointer;font-weight:bold}
    [data-ig-choice-editor] :is(select,input,button){font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:8px;max-width:100%;min-width:0;padding:5px 8px}
    [data-ig-choice-editor] [data-option]{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin:4px 0}
    [data-ig-choice-editor] [data-option] input{flex:1 1 8em}
  `;document.head.append(style);
  function mount({view,form,isCurrent}){
    const t=words[window.tenantI18n?.language]||words.en;
    const key=view.draftKey+':choices',entry=node('button',t.edit),editor=node('details'),title=node('summary'),mode=labeled(node('select'),t.buttons);
    const list=node('div'),hint=node('small',t.mobile),add=node('button',t.add),clearButton=node('button',t.clear);
    editor.dataset.igChoiceEditor='';editor.hidden=true;entry.dataset.igChoiceOpen='';entry.hidden=true;
    const menu=view.menu.parentElement;menu.append(entry);
    mode.add(new Option(t.quick,'quick_replies'));mode.add(new Option(t.buttons,'buttons'));
    editor.append(title,mode,list,hint,add,clearButton);form.prepend(editor);
    let value=null,loaded=false;
    const active=()=>isCurrent()&&view.canReply&&view.canSendTemplates&&!view.changing&&!view.sending;
    const blank=()=>({type:value.kind==='quick_replies'?'reply':'postback',title:''});
    const max=()=>value.kind==='quick_replies'?13:3;
    function save(){if(value)sessionStorage.setItem(key,JSON.stringify(value));else sessionStorage.removeItem(key);}
    function paint(){
      if(!value){editor.hidden=true;return;}
      mode.value=value.kind;title.textContent=(value.kind==='buttons'?t.buttons:t.quick)+' · '+value.options.length;
      hint.hidden=value.kind!=='quick_replies';add.disabled=value.options.length>=max();list.replaceChildren();
      value.options.forEach((item,index)=>{
        const row=node('div'),name=labeled(node('input'),t.title),remove=node('button','×');row.dataset.option='';
        name.value=item.title;name.oninput=()=>{item.title=name.value;save();};remove.setAttribute('aria-label',t.remove);
        if(value.kind==='buttons'){
          const type=labeled(node('select'),t.buttons);type.add(new Option(t.reply,'postback'));type.add(new Option(t.link,'web_url'));type.value=item.type;
          type.onchange=()=>{item.type=type.value;if(item.type==='web_url')item.url='';else delete item.url;save();paint();};
          row.append(type);
        }
        row.append(name);
        if(item.type==='web_url'){
          const url=labeled(node('input'),t.url);url.type='url';url.value=item.url||'';
          url.oninput=()=>{item.url=url.value;save();};row.append(url);
        }
        remove.onclick=()=>{if(!active())return;value.options.splice(index,1);if(!value.options.length)value=null;save();paint();update();};
        row.append(remove);list.append(row);
      });
      editor.hidden=!active();
    }
    function clear(){value=null;save();paint();update();}
    clearButton.onclick=()=>{if(isCurrent()&&view.canReply&&!view.sending&&!view.changing)clear();};
    entry.onclick=()=>{
      if(!active())return;
      if(!value)value={kind:'quick_replies',options:[{type:'reply',title:''}]};
      save();paint();editor.open=true;menu.parentElement.open=false;list.querySelector('input')?.focus();
    };
    mode.onchange=()=>{
      if(!active())return;
      if(mode.value==='buttons'&&value.options.length>3){mode.value=value.kind;view.notice.textContent=t.buttons+' · 3';return;}
      value={kind:mode.value,options:value.options.map(item=>({type:mode.value==='buttons'?'postback':'reply',title:item.title}))};
      save();paint();
    };
    add.onclick=()=>{if(!active()||value.options.length>=max())return;value.options.push(blank());save();paint();list.lastElementChild.querySelector('input').focus();};
    function update(){
      if(!loaded&&isCurrent()&&view.canReply&&view.work){
        loaded=true;try{value=JSON.parse(sessionStorage.getItem(key));}catch{value=null;}
        if(value&&(!['buttons','quick_replies'].includes(value.kind)||!Array.isArray(value.options)))value=null;
        paint();
      }
      entry.hidden=!active();
      editor.hidden=!isCurrent()||!view.canReply||!value;
      for(const input of editor.querySelectorAll('input,select,button'))input.disabled=!active();
      if(value)add.disabled=!active()||value.options.length>=max();
      clearButton.disabled=view.changing||view.sending;
      view.updateMenu();
    }
    function validated(text,quote){
      if(!value)return null;
      if(!view.canSendTemplates)throw Error(({ru:'Кнопки сейчас недоступны. Уберите их, чтобы отправить текст.',az:'Düymələr hazırda əlçatan deyil. Mətn göndərmək üçün onları silin.',en:'Buttons are unavailable. Remove them to send plain text.'})[window.tenantI18n?.language]||t.invalid);
      if(quote)throw Error(t.quote);
      if(value.kind==='buttons'&&Array.from(text).length>640)throw Error(t.length);
      if(!value.options.length||value.options.length>max())throw Error(t.invalid);
      const options=value.options.map(item=>{
        if(!item.title.trim()||Array.from(item.title).length>20||/[\x00-\x1f]/.test(item.title))throw Error(t.invalid);
        if(item.type==='web_url'){
          let url;try{url=new URL(item.url);}catch{throw Error(t.invalid);}
          if(url.protocol!=='https:'||!url.hostname||url.username||url.password||/[\s\\]/.test(item.url)||new TextEncoder().encode(item.url).length>2000)throw Error(t.invalid);
        }
        return {...item};
      });
      return {kind:value.kind,options};
    }
    return {update,clear,validated,value:()=>value};
  }
  window.tenantInstagramChoices={mount};
})();
