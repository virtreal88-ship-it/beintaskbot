/* Group already-authorized comment rows by their native publication ID. */
(()=>{
  const text=()=>({
    ru:['Публикация','Открыть публикацию'],az:['Paylaşım','Paylaşımı aç'],en:['Publication','Open publication']
  }[window.tenantI18n?.language]||['Publication','Open publication']);
  window.tenantCommentPublications=({panel,body,identify,render})=>{
    const groups=new Map(),heading=document.createElement('h3'),list=document.createElement('div');
    panel.detail.prepend(heading);panel.list.append(list);
    let selected=null;
    function choose(id,focus=false){
      const group=groups.get(id);if(!group)return;
      selected=id;heading.textContent=group.title;
      for(const [key,item] of groups)item.button.setAttribute('aria-pressed',String(key===id));
      body.replaceChildren(group.contents);panel.select({focus});
    }
    function clear(){
      for(const group of groups.values())group.contents.replaceChildren();
      groups.clear();list.replaceChildren();body.replaceChildren();heading.textContent='';
    }
    return {
      update(rows,{append=false}={}){
        const prior=selected;if(!append)clear();
        for(const row of rows){
          const item=identify(row);
          if(!item||typeof item.id!=='string'||!/^[0-9]{1,32}$/.test(item.id))continue;
          let group=groups.get(item.id);
          if(!group){
            const title=item.title||text()[0]+' · '+item.id;
            const button=document.createElement('button');button.type='button';button.className='operator-row';
            button.textContent=title;button.setAttribute('aria-pressed','false');
            button.onclick=()=>choose(item.id,true);
            const contents=document.createElement('div');group={button,contents,title};
            groups.set(item.id,group);list.append(button);
          }
          group.contents.append(render(row));
        }
        const candidate=groups.has(prior)?prior:groups.keys().next().value;
        if(candidate&&(!append||!selected))choose(candidate);
        return groups.size;
      },
      clear,
    };
  };
})();
