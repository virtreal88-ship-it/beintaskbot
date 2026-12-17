/* One scoped directory. Cached CRM entries retain their provider identity;
   this controller never imports, merges or refreshes an external provider. */
(()=>{'use strict';
const $=id=>document.getElementById(id),view=$('view-customers');if(!view)return;
const esc=value=>String(value??'').replace(/[&<>"']/g,char=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const uuid=value=>/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(value||''));
const copy={
ru:{duplicatePhone:'Контакт с таким номером уже есть. Найдите его по номеру.',stale:'Не удалось обновить контакты. Показан последний загруженный список.',syncRelationBlocked:'Связь не изменена: безопасная синхронизация этой операции с внешней CRM ещё не настроена.',title:'Контакты',source:'Источник',native:'BeinOne',kommo:'Kommo — сохранённая история',search:'Поиск по имени, телефону или email',refresh:'Обновить список',create:'+ Создать контакт',edit:'Редактировать контакт',open:'Открыть',close:'Закрыть',cancel:'Отмена',save:'Сохранить',previous:'Назад',next:'Далее',loading:'Загрузка…',checking:'Проверяем текущий доступ…',empty:'Контактов пока нет.',emptyKommo:'Сохранённых записей Kommo пока нет.',noMatches:'По вашему запросу ничего не найдено.',error:'Не удалось получить контакты. Повторите чтение списка.',denied:'Текущие права не разрешают читать этот источник контактов.',unavailable:'Этот источник сейчас недоступен.',retry:'Повторить чтение',historical:'Это сохранённая история Kommo, а не запрос актуальных данных во внешнюю CRM.',disconnected:'Kommo сейчас не подключена. Показана разрешённая сохранённая история.',contextHistorical:'Сохранённый контекст из истории. Внешняя CRM не запрашивается.',context:'Контекст сохранённой сделки',contextHelp:'Подтверждённая связь с отдельной карточкой контакта не сохранена. Показан контекст этой сделки; контакт не создан и не объединён.',nativeScope:'Контакты BeinOne',entryScope:'Сохранённые записи Kommo',outOfRange:'На этой странице записей нет. Общее количество относится ко всей выбранной выборке.',firstPage:'На первую страницу',found:'Найдено',shown:'Показано',of:'из',name:'Имя',phone:'Телефон',email:'Email',company:'Компания',noCompany:'Компания не выбрана',general:'Данные',companies:'Компании',deals:'Сделки',dialogs:'Диалоги',relatedDenied:'Этот раздел недоступен по текущим правам. Основные данные контакта доступны.',relatedError:'Не удалось загрузить этот раздел.',noDeals:'Связанных сделок нет.',noPhone:'Телефон не указан',noEmail:'Email не указан',readOnly:'Сохранённая внешняя запись доступна только для чтения.',cardError:'Запись удалена, недоступна или ссылка устарела.',saveError:'Не удалось сохранить. Ввод сохранён.',saved:'Контакт сохранён.',partial:'Контакт сохранён, но связь с компанией не сохранена. Повторите только настройку связи.',unknown:'Подтверждение сохранения не получено. Контакт мог быть сохранён. Сначала проверьте результат; новый контакт автоматически не создаётся.',checkSave:'Проверить сохранение',notSaved:'Контакт с выбранным идентификатором не найден. Можно явно повторить тот же запрос.',retrySave:'Повторить сохранение',discard:'Есть несохранённые изменения. Закрыть без сохранения?',archive:'Архивировать',archiveConfirm:'Архивировать этот контакт? Связанные записи сохранятся.',archived:'Контакт архивирован.',assign:'Связать',unlink:'Убрать связь',linkConfirm:'Изменить связь с этой компанией? Сам контакт сохранится.',dealLinkConfirm:'Изменить контакт у выбранной сделки?',fullDeal:'Открыть исходную сделку',dialogsHelp:'Карточка не загружает историю диалогов. История сохраняется в существующем канале.',limited:'Это действие недоступно по текущим правам.',technical:'Технические подробности',companyAssignDenied:'Привязка к другой компании недоступна по текущим правам. Доступные варианты сохраняют действующее ограничение.',companyError:'Список компаний недоступен. Существующая связь сохранится.',bindingMessage:'Ссылка относится к другой компании или содержит некорректную привязку. Выбранная запись не открыта. Компания автоматически не переключается.',bindingReset:'Закрыть ссылку и открыть список текущей компании',proofError:'Не удалось проверить текущий доступ. Данные скрыты, сохранение заблокировано. Повторите проверку.',proofRetry:'Проверить доступ',saveReadError:'Сохранение подтверждено. Список не удалось перечитать; повторять запись не нужно.'},
az:{duplicatePhone:'Bu nömrə ilə əlaqə artıq var. Nömrə ilə axtarın.',stale:'Əlaqələri yeniləmək mümkün olmadı. Son yüklənmiş siyahı göstərilir.',syncRelationBlocked:'Əlaqə dəyişdirilmədi: bu əməliyyatın xarici CRM ilə təhlükəsiz sinxronizasiyası hələ qurulmayıb.',title:'Əlaqələr',source:'Mənbə',native:'BeinOne',kommo:'Kommo — saxlanılan tarixçə',search:'Ad, telefon və ya email üzrə axtarış',refresh:'Siyahını yenilə',create:'+ Əlaqə yarat',edit:'Əlaqəni redaktə et',open:'Aç',close:'Bağla',cancel:'Ləğv et',save:'Yadda saxla',previous:'Əvvəlki',next:'Növbəti',loading:'Əlaqələr yüklənir…',checking:'Cari giriş yoxlanılır…',empty:'Hələ əlaqə yoxdur.',emptyKommo:'Hələ saxlanılan Kommo qeydi yoxdur.',noMatches:'Sorğuya uyğun nəticə yoxdur.',error:'Əlaqələri almaq olmadı. Siyahını yenidən oxuyun.',denied:'Cari hüquqlar bu əlaqə mənbəyini oxumağa icazə vermir.',unavailable:'Bu mənbə hazırda əlçatan deyil.',retry:'Yenidən oxu',historical:'Bu, xarici CRM-dən aktual sorğu deyil, Kommo-nun saxlanılan tarixçəsidir.',disconnected:'Kommo hazırda qoşulmayıb. İcazəli saxlanılan tarixçə göstərilir.',contextHistorical:'Tarixçədən saxlanılan kontekstdir. Xarici CRM-ə sorğu göndərilmir.',context:'Saxlanılan sövdələşmənin konteksti',contextHelp:'Ayrıca əlaqə kartı ilə təsdiqlənmiş bağ saxlanılmayıb. Bu sövdələşmənin konteksti göstərilir; əlaqə yaradılmır və birləşdirilmir.',nativeScope:'BeinOne əlaqələri',entryScope:'Saxlanılan Kommo qeydləri',outOfRange:'Bu səhifədə qeyd yoxdur. Ümumi say seçilmiş bütün nəticələrə aiddir.',firstPage:'İlk səhifəyə',found:'Tapıldı',shown:'Göstərilir',of:'cəmi',name:'Ad',phone:'Telefon',email:'Email',company:'Şirkət',noCompany:'Şirkət seçilməyib',general:'Məlumatlar',companies:'Şirkətlər',deals:'Sövdələşmələr',dialogs:'Dialoqlar',relatedDenied:'Cari hüquqlar bu bölməyə giriş vermir. Əlaqənin əsas məlumatları əlçatandır.',relatedError:'Bu bölməni yükləmək olmadı.',noDeals:'Əlaqəli sövdələşmə yoxdur.',noPhone:'Telefon göstərilməyib',noEmail:'Email göstərilməyib',readOnly:'Saxlanılan xarici qeyd yalnız oxumaq üçündür.',cardError:'Qeyd silinib, əlçatan deyil və ya keçid köhnəlib.',saveError:'Yadda saxlamaq olmadı. Daxil etdikləriniz saxlanılıb.',saved:'Əlaqə yadda saxlanıldı.',partial:'Əlaqə yadda saxlanıldı, lakin şirkətlə bağ saxlanılmadı. Yalnız əlaqələndirməni təkrarlayın.',unknown:'Yadda saxlama təsdiqi alınmadı. Əlaqə saxlanılmış ola bilər. Əvvəl nəticəni yoxlayın; yeni əlaqə avtomatik yaradılmır.',checkSave:'Yadda saxlamanı yoxla',notSaved:'Seçilmiş identifikatorla əlaqə tapılmadı. Eyni sorğunu açıq şəkildə təkrarlamaq olar.',retrySave:'Yadda saxlamanı təkrarla',discard:'Saxlanılmamış dəyişikliklər var. Yadda saxlamadan bağlansın?',archive:'Arxivlə',archiveConfirm:'Bu əlaqə arxivlənsin? Əlaqəli qeydlər saxlanılacaq.',archived:'Əlaqə arxivləndi.',assign:'Əlaqələndir',unlink:'Əlaqəni ayır',linkConfirm:'Bu şirkətlə əlaqə dəyişdirilsin? Əlaqənin özü saxlanılacaq.',dealLinkConfirm:'Seçilmiş sövdələşmənin əlaqəsi dəyişdirilsin?',fullDeal:'İlkin sövdələşməni aç',dialogsHelp:'Kart dialoq tarixçəsini yükləmir. Tarixçə mövcud kanalda saxlanılır.',limited:'Cari hüquqlar bu əməliyyata icazə vermir.',technical:'Texniki təfərrüatlar',companyAssignDenied:'Cari hüquqlar başqa şirkətlə əlaqələndirməyə icazə vermir. Mövcud seçimlər bu məhdudiyyəti qoruyur.',companyError:'Şirkət siyahısı əlçatan deyil. Mövcud bağ saxlanılacaq.',bindingMessage:'Keçid başqa şirkətə aiddir və ya şirkət bağı yanlışdır. Seçilmiş qeyd açılmayıb. Şirkət avtomatik dəyişdirilmir.',bindingReset:'Keçidi bağla və cari şirkətin siyahısını aç',proofError:'Cari girişi yoxlamaq olmadı. Məlumatlar gizlədilib, yadda saxlama bloklanıb. Yenidən yoxlayın.',proofRetry:'Girişi yoxla',saveReadError:'Yadda saxlama təsdiqləndi. Siyahını yenidən oxumaq olmadı; yazını təkrarlamaq lazım deyil.'},
en:{duplicatePhone:'A contact already uses this number. Search for it by phone.',stale:'Could not refresh contacts. Showing the last loaded list.',syncRelationBlocked:'Link not changed: safe synchronization of this operation with the external CRM is not configured yet.',title:'Contacts',source:'Source',native:'BeinOne',kommo:'Kommo — saved history',search:'Search name, phone or email',refresh:'Reload list',create:'+ Create contact',edit:'Edit contact',open:'Open',close:'Close',cancel:'Cancel',save:'Save',previous:'Previous',next:'Next',loading:'Loading contacts…',checking:'Checking current access…',empty:'No contacts yet.',emptyKommo:'No saved Kommo entries yet.',noMatches:'No matches for your search.',error:'Could not load contacts. Retry reading the list.',denied:'Current permissions do not allow reading this contact source.',unavailable:'This source is currently unavailable.',retry:'Retry reading',historical:'This is saved Kommo history, not a live request to the external CRM.',disconnected:'Kommo is currently disconnected. Authorized saved history is shown.',contextHistorical:'Saved historical context. No external CRM is queried.',context:'Saved lead context',contextHelp:'A verified link to a separate contact card was not saved. This lead’s context is shown; no contact is created or merged.',nativeScope:'BeinOne contacts',entryScope:'Saved Kommo entries',outOfRange:'There are no entries on this page. The total covers the full selected result set.',firstPage:'First page',found:'Found',shown:'Showing',of:'of',name:'Name',phone:'Phone',email:'Email',company:'Company',noCompany:'No company selected',general:'Details',companies:'Companies',deals:'Leads',dialogs:'Conversations',relatedDenied:'Current permissions do not allow this section. The contact’s main details remain available.',relatedError:'Could not load this section.',noDeals:'No related leads.',noPhone:'Phone not provided',noEmail:'Email not provided',readOnly:'This saved external entry is read only.',cardError:'The entry was removed, is unavailable, or the link is outdated.',saveError:'Could not save. Your input has been retained.',saved:'Contact saved.',partial:'The contact was saved, but the company link was not. Retry only the link operation.',unknown:'Save confirmation was not received. The contact may have been saved. Check the result first; no new contact is created automatically.',checkSave:'Check save result',notSaved:'No contact with the selected identifier was found. You can explicitly retry the same request.',retrySave:'Retry saving',discard:'You have unsaved changes. Close without saving?',archive:'Archive',archiveConfirm:'Archive this contact? Related records will be retained.',archived:'Contact archived.',assign:'Link',unlink:'Unlink',linkConfirm:'Change this company link? The contact itself will be retained.',dealLinkConfirm:'Change the contact linked to the selected lead?',fullDeal:'Open original lead',dialogsHelp:'This card does not load conversation history. History is retained in the existing channel.',limited:'Current permissions do not allow this action.',technical:'Technical details',companyAssignDenied:'Current permissions do not allow linking to another company. The available options preserve this restriction.',companyError:'The company list is unavailable. The existing link will be retained.',bindingMessage:'This link belongs to another company or has an invalid company binding. The selected entry was not opened. Your company is not switched automatically.',bindingReset:'Close this link and open the current company’s list',proofError:'Could not verify current access. Data is concealed and saving is blocked. Retry the access check.',proofRetry:'Check access',saveReadError:'The save was confirmed. The list could not be read again; do not repeat the write.'}};
const t=key=>(copy[window.tenantI18n?.language]||copy.en)[key]||key;
const allSources=()=>({ru:'Все источники',az:'Bütün mənbələr',en:'All sources'})[window.tenantI18n?.language]||'All sources';
const operatorDataAllowed=()=>{
 const integrations=profile?.integrations;
 const connected=Array.isArray(integrations)
  ? integrations.some(row=>row?.provider==='beinsystems_operator')
  : Boolean(integrations?.beinsystems_operator);
 return connected&&(profile.member?.role==='owner'||(profile.member?.permissions||[]).some(
  value=>value==='operator_data'||value==='operator_data:view'));
};
const operatorLinkAllowed=()=>!!profile&&(profile.member?.role==='owner'||(profile.member?.permissions||[]).some(value=>value==='operator_data'||value==='operator_data:link'));
let profile=null,profileKey='',paused=true,epoch=0,listRevision=0,cardRevision=0,formRevision=0,page=null,readState='idle',readError='',source='',query='',offset=0,limit=50,flight=null,loadedKey='',loadedAt=0,debounce=null,card=null,formState=null,navigating=false,lastRoute='',message='',routeRevision=0,accessProof=null,bindingError=false;
const identity=data=>data?.member?String(data.member.tenant_id)+':'+String(data.member.telegram_id):'';
// Profile consumers expose integrations as either records or a provider-keyed
// map. Normalize only the Kommo comparison data; listing flags remain authority.
function kommoMetadata(value){
 const record=item=>item!==null&&typeof item==='object'&&!Array.isArray(item);
 if(Array.isArray(value))return value.filter(item=>record(item)&&item.provider==='kommo').map(item=>({provider:'kommo',...item}));
 if(!record(value))return [];
 return Object.entries(value).filter(([provider,item])=>provider==='kommo'||record(item)&&item.provider==='kommo').map(([,item])=>record(item)?{provider:'kommo',...item}:{provider:'kommo',value:item});
}
const fingerprint=data=>JSON.stringify([identity(data),data?.member?.active,data?.member?.role,[...(Array.isArray(data?.member?.permissions)?data.member.permissions:[])].sort(),data?.member?.department_id,data?.capabilities?.actions?.customers,data?.capabilities?.actions?.tasks,data?.capabilities?.actions?.support,data?.capabilities?.support,data?.role_permissions,data?.capabilities?.modules?.customers,data?.capabilities?.modules?.deals,data?.capabilities?.pipeline_scope,data?.capabilities?.deal_board,data?.member?.workflow,kommoMetadata(data?.integrations).map(({updated_at,...binding})=>binding)]);
const active=()=>!paused&&!accessProof&&profile?.member?.active===true;
const visible=()=>view.classList.contains('active');
const scope=()=>({epoch,owner:identity(profile),tenant:String(profile?.member?.tenant_id||''),user:String(profile?.member?.telegram_id||'')});
const current=s=>s.epoch===epoch&&s.owner===identity(profile)&&active();
function scopedURL(path,s){const url=new URL(path,location.origin);url.searchParams.set('expected_tenant_id',s.tenant);url.searchParams.set('expected_user_id',s.user);return url.pathname+url.search}
async function api(path,options={},s=scope()){
 if(!current(s)){const error=Error('Contact scope changed');error.stale=true;throw error}
 const response=await fetch(scopedURL(path,s),{credentials:'same-origin',cache:'no-store',...options,headers:{'Content-Type':'application/json',...(options.headers||{})}});
 let data;try{data=await response.json()}catch(_){const error=Error('Unparseable contact response');error.status=response.status;error.unknown=true;throw error}
 if(!current(s)){const error=Error('Contact scope changed');error.stale=true;throw error}
 if(!response.ok||data?.success!==true){const error=Error(data?.error||'Contact request failed');error.status=response.status;error.unknown=response.ok;error.code=data?.code||data?.error;error.payload=data;throw error}return data;
}
async function renderCompanyTab(token,panel){
 panel.replaceChildren();
 const companies=token.row.companies||[];
 if(!companies.length){panel.textContent=t('noCompany');return;}
 await Promise.all(companies.map(async company=>{
  const section=document.createElement('section'),title=document.createElement('h3');
  title.textContent=company.name;section.append(title);panel.append(section);
  if(!operatorDataAllowed())return;
  const status=document.createElement('p');
  status.setAttribute('role','status');status.textContent=t('loading');section.append(status);
  try{
   const fields={entity_type:'company',entity_id:company.id};
   const response=await api('/api/platform/operator/links?'+new URLSearchParams(fields),{},token.scope);
   if(!cardCurrent(token)||!section.isConnected)return;
   const accounts=[...new Set((response.links||[]).filter(link=>link.status==='confirmed'&&link.external_type==='account').map(link=>link.external_id))];
   await Promise.all(accounts.map(async account=>{
    const profileRow=document.createElement('p');
    profileRow.textContent=account;section.append(profileRow);
    try{
     const data=await operatorCommand(token.scope,'account-info',{...fields,account});
     if(!cardCurrent(token)||!section.isConnected)return;
     const info=data.account_info||{};
     const labels=({
      ru:{partner_name:'Партнёр',last_contact:'Последний контакт'},
      az:{partner_name:'Tərəfdaş',last_contact:'Son əlaqə'},
      en:{partner_name:'Partner',last_contact:'Last contact'}
     })[window.tenantI18n?.language]||{partner_name:'Partner',last_contact:'Last contact'};
     for(const [key,label] of Object.entries(labels)){
      if(!info[key])continue;
      const field=document.createElement('p');field.textContent=label+' · '+info[key];section.append(field);
     }
    }catch(error){if(cardCurrent(token))profileRow.append(document.createTextNode(' · '+t('relatedError')));}
   }));
   if(cardCurrent(token))status.remove();
  }catch(error){if(cardCurrent(token))status.textContent=t(error.status===403?'relatedDenied':'relatedError');}
 }));
}
function operatorCommand(s,path,fields){
 return api('/api/platform/operator/'+path,{method:'POST',body:JSON.stringify({
  ...fields,expected_tenant_id:s.tenant,expected_user_id:s.user
 })},s);
}

function ownedCard(){const modal=$('nativeEntityCard');return !!modal&&!!card&&modal.dataset.contactsDirectoryOwner===String(card.revision)}
let embeddedNodes;
function moveContactEditor(panel){
 const ids=['nativeContactModalError','nativeContactSyncReceipt','nativeContactForm'];
 embeddedNodes=ids.map(id=>{const node=$(id),anchor=document.createComment(id);node.before(anchor);panel.append(node);return {node,anchor};});
 panel.closest('#nativeEntityCard').setAttribute('data-embedded-contact-editor','');
}
function detachContactEditor(){
 if(!embeddedNodes)return;
 for(const {node,anchor} of embeddedNodes)anchor.replaceWith(node);
 embeddedNodes=null;
 $('nativeEntityCard')?.removeAttribute('data-embedded-contact-editor');
}
function resetEmbeddedEditor(){
 if(!embeddedNodes)return;
 formRevision++;formState=null;
 detachContactEditor();
 resetForm();
}
function formCurrent(state){return state===formState&&state.revision===formRevision&&current(state.scope)&&(!state.originCurrent||state.originCurrent())&&(!state.previousCard?.isCurrent||state.previousCard.isCurrent())&&(state.embedded?ownedCard()&&card===state.previousCard&&cardCurrent(card):$('nativeContactModal').classList.contains('show'))}
function resetForm(){$('contactCompanyPicker')?.remove();$('nativeContactCompany').hidden=false;$('nativeContactCompany').closest('label').hidden=false;$('nativeContactForm').querySelector('[type=submit]').hidden=false;window.tenantCrmSaveReceipt?.clear('nativeContactSyncReceipt');const form=$('nativeContactForm');form.reset();$('nativeContactId').value='';$('nativeContactCompany').replaceChildren();form.dataset.dirty='false';form.querySelectorAll('input,select,button').forEach(node=>{node.disabled=false;if('readOnly'in node)node.readOnly=false});$('nativeContactModalError').textContent='';$('contactsCheckSave')?.remove();$('contactsCompanyPermission')?.remove()}
function clearOwned(){resetEmbeddedEditor();window.tenantCrmSaveReceipt?.clear('contactsSyncReceipt');bindingError=false;accessProof=null;curtain(false);routeRevision++;epoch++;listRevision++;cardRevision++;formRevision++;clearTimeout(debounce);flight=null;page=null;loadedKey='';loadedAt=0;readState='idle';readError='';message='';$('customersList').replaceChildren();$('customersNotice').textContent='';$('customerCount').textContent=t('checking');if(ownedCard()){const modal=$('nativeEntityCard');modal.classList.remove('show');$('nativeEntityBody').replaceChildren();$('nativeEntityTitle').textContent='';delete modal.dataset.contactsDirectoryOwner}card=null;formState=null;$('nativeContactModal').classList.remove('show');resetForm();$('customerSearch').value='';render();}
function translate(){
 $('contactsTitle').textContent=t('title');$('contactsSourceTitle').textContent=t('source');$('contactsSource').options[0].textContent=t('native');$('contactsSource').options[1].textContent=t('kommo');$('contactsSource').options[2].textContent=allSources();$('customerSearch').placeholder=t('search');$('customerSearch').setAttribute('aria-label',t('search'));$('customersRefresh').querySelector('span').textContent=t('refresh');$('nativeContactCreate').textContent=t('create');$('contactsPrevious').textContent=t('previous');$('contactsNext').textContent=t('next');
 const labels={nativeContactName:'name',nativeContactPhone:'phone',nativeContactEmail:'email',nativeContactCompany:'company'};for(const [id,key]of Object.entries(labels)){const label=$(id).closest('label');if(label?.firstChild?.nodeType===3)label.firstChild.textContent=t(key)}
 $('nativeContactModal').querySelectorAll('[data-crm-close]').forEach(button=>{if(!button.classList.contains('close'))button.textContent=t('cancel');button.setAttribute('aria-label',t('close'))});$('nativeContactForm').querySelector('[type=submit]').textContent=formState?.phase==='contact_saved'?t('assign'):t('save');$('nativeContactModalTitle').textContent=t(formState?.mode==='edit'?'edit':'create');
}
function render(){translate();const ready=active(),meta=page?.sources||[],external=meta.find(item=>item.source==='kommo');$('contactsSourceControl').hidden=readState!=='error'&&!(page||source);$('contactsSource').disabled=!ready||(readState==='loading'&&!page);for(const option of $('contactsSource').options){const item=meta.find(row=>row.source===option.value);option.disabled=!!item&&(!item.allowed||!item.available)}if(source)$('contactsSource').value=source;
 $('customerSearch').disabled=!ready;$('customerSearch').value=ready?query:'';$('customersRefresh').disabled=!ready||(readState==='loading'&&!page);$('nativeContactCreate').hidden=!ready||source==='kommo'||page?.actions?.create!==true;$('contactsPrevious').disabled=!ready||(readState==='loading'&&!page)||offset===0;$('contactsNext').disabled=!ready||(readState==='loading'&&!page)||page?.next_offset==null;$('contactsPagination').hidden=!ready||!page?.total;
 $('contactsSourceLabel').textContent=source==='all'?allSources():t(source==='kommo'?'kommo':'native');$('contactsAccessRetry').hidden=!accessProof?.failed;$('contactsAccessRetry').textContent=t('proofRetry');$('contactsStatus').textContent=accessProof?.failed?t('proofError'):!ready?t(paused||accessProof?'checking':'denied'):message||(source==='kommo'?(external?.reason==='integration_not_connected'?t('disconnected')+' ':'')+t('historical'):'');
 const list=$('customersList');list.setAttribute('aria-busy',String(ready&&readState==='loading'));$('customersNotice').dataset.contactBindingError=String(bindingError);$('customersNotice').textContent=readState==='error'?readError:'';$('customersNotice').classList.toggle('show',readState==='error');
 if(!ready){list.replaceChildren();$('customerCount').textContent=t(!profile?'loading':paused||accessProof?'checking':'denied');return}
 if(!page&&(readState==='loading'||readState==='idle')){list.innerHTML='<p class="empty" role="status">'+esc(t('loading'))+'</p>';$('customerCount').textContent=t('loading');return}
 if(readState==='error'&&bindingError){list.innerHTML='<div class="empty"><button class="outline" id="contactsBindingReset" type="button">'+esc(t('bindingReset'))+'</button></div>';$('contactsBindingReset').onclick=()=>{clearContactSelection();bindingError=false;page=null;loadedKey='';readState='idle';void route()};$('customerCount').textContent='—';return}if(readState==='error'&&!page){list.innerHTML='<div class="empty"><button class="outline" id="contactsRetry" type="button">'+esc(t('retry'))+'</button></div>';$('contactsRetry').onclick=()=>refresh(undefined,true);$('customerCount').textContent='—';return}
 const rows=page?.data||[],scopeLabel=source==='all'?allSources():t(source==='kommo'?'entryScope':'nativeScope');$('customerCount').textContent=scopeLabel+' · '+t('found')+': '+String(page.total)+(rows.length?' · '+t('shown')+' '+(offset+1)+'–'+(offset+rows.length)+' '+t('of')+' '+page.total:'');
 if(!rows.length&&page.total>0){list.innerHTML='<p class="empty">'+esc(t('outOfRange'))+'</p><button class="outline" type="button" id="contactsFirstPage">'+esc(t('firstPage'))+'</button>';$('contactsFirstPage').onclick=()=>{offset=0;listURL(true);void refresh(undefined,true)};return}if(!rows.length){list.innerHTML='<p class="empty">'+esc(t(page?.state==='unavailable'?'unavailable':query?'noMatches':source==='kommo'?'emptyKommo':'empty'))+'</p>';return}
 const template=document.createElement('template');template.innerHTML=rows.map(row=>{
  const editable=row.kind==='native_contact'&&row.actions?.update===true;
  const name=esc(row.display_name||row.contact_name||row.lead_name||t('context'));
  const primary=editable?'data-contact-edit="'+esc(row.id)+'"':'data-contact-open="'+esc(row.key)+'"';
  const related=({ru:'Связи',en:'Related records',az:'Əlaqələr'})[window.tenantI18n?.language]||'Əlaqələr';
  return '<article class="row contacts-directory-row" data-contact-key="'+esc(row.key)+'"><div><button type="button" class="crm-record-name" '+primary+'>'+name+'</button>'+(window.tenantCompanyPriorityBadge?.(row.new_companies)||'')+'<div class="sub">'+esc(row.phone||t('noPhone'))+(row.email?' · '+esc(row.email):'')+'</div><small class="sub">'+esc(row.kind==='legacy_deal_context'?t('context'):row.source==='native'?t('native'):t('kommo'))+'</small></div>'+
    (editable?'<div class="crm-toolbar-actions"><button class="outline" type="button" data-contact-open="'+esc(row.key)+'">'+related+'</button></div>':'')+'</article>';
 }).join('');
 const existing=new Map([...list.children].map(node=>[node.dataset.contactKey,node]));let cursor=list.firstElementChild;
 for(const fresh of [...template.content.children]){const old=existing.get(fresh.dataset.contactKey),node=old?.outerHTML===fresh.outerHTML?old:fresh;existing.delete(fresh.dataset.contactKey);if(old&&old!==node){if(cursor===old)cursor=node;old.replaceWith(node)}if(node!==cursor)list.insertBefore(node,cursor);else cursor=cursor.nextElementSibling}for(const node of existing.values())node.remove();
 list.querySelectorAll('[data-contact-open]').forEach(button=>button.onclick=()=>openEntry(rows.find(row=>row.key===button.dataset.contactOpen)));list.querySelectorAll('[data-contact-edit]').forEach(button=>button.onclick=()=>openForm('edit',button.dataset.contactEdit));
 list.querySelectorAll('[data-contact-key]').forEach(card=>card.onclick=event=>{
  if(event.defaultPrevented||event.target.closest('button,a,input,select,textarea,label'))return;
  card.querySelector('.crm-record-name')?.click();
 });
}
/* A source key is unique only inside its selected company. Binding is an
   intent restriction; it never supplies authority or switches workspaces. */
function bindingProblem(url=new URL(location.href)){
 const values=url.searchParams.getAll('contacts_tenant'),historyValue=history.state?.contactsTenant;
 if(values.length&&(values.length!==1||!uuid(values[0])))return true;
 if(historyValue!==undefined&&(!uuid(historyValue)||values.length&&historyValue.toLowerCase()!==values[0].toLowerCase()))return true;
 const tenant=String(profile?.member?.tenant_id||'').toLowerCase();
 return !!(values.length&&values[0].toLowerCase()!==tenant||historyValue!==undefined&&historyValue.toLowerCase()!==tenant);
}
function checkBinding(){
 if(!bindingProblem()){bindingError=false;return true}
 bindingError=true;routeRevision++;listRevision++;flight=null;page=null;loadedKey='';readState='error';readError=t('bindingMessage');
 if(ownedCard()){$('nativeEntityCard').classList.remove('show');$('nativeEntityBody').replaceChildren();$('nativeEntityTitle').textContent='';delete $('nativeEntityCard').dataset.contactsDirectoryOwner;card=null;cardRevision++}
 render();return false;
}
function clearContactSelection(selectedLegacy){
 const url=new URL(location.href),contactRoute=url.searchParams.get('view')==='customers';
 const ownLegacy=contactRoute||url.searchParams.get('view')!=='deals'&&(url.searchParams.has('contacts_tenant')||!!selectedLegacy&&url.searchParams.get('deal_id')===selectedLegacy);
 for(const key of ['contacts_source','contacts_search','contacts_offset','contact_id','contacts_entry','contacts_tenant'])url.searchParams.delete(key);
 if(ownLegacy)url.searchParams.delete('deal_id');
 const state={...history.state,contactsCard:false,contacts:null};delete state.contactsTenant;history.replaceState(state,'',url);
 source='';query='';offset=0;
}
function routeState(){const p=new URL(location.href).searchParams;return {source:['native','kommo','all'].includes(p.get('contacts_source'))?p.get('contacts_source'):'',query:(p.get('contacts_search')||'').slice(0,120),offset:/^\d+$/.test(p.get('contacts_offset')||'')?Number(p.get('contacts_offset')):0,native:p.get('contact_id'),entry:p.get('contacts_entry'),legacy:p.get('deal_id')}}
function listURL(push=false){if(!checkBinding())return false;const url=new URL(location.href);url.searchParams.set('view','customers');if(source)url.searchParams.set('contacts_source',source);else url.searchParams.delete('contacts_source');if(query)url.searchParams.set('contacts_search',query);else url.searchParams.delete('contacts_search');if(offset)url.searchParams.set('contacts_offset',String(offset));else url.searchParams.delete('contacts_offset');const state={...history.state,view:'customers',contacts:{source,query,offset,scroll:window.scrollY||0}};history[push?'pushState':'replaceState'](state,'',url);return true}
function writeCardRoute(row,legacyDealId){if(!checkBinding()||visible()&&!listURL())return false;const url=new URL(location.href);for(const key of ['contact_id','contacts_entry','deal_id'])url.searchParams.delete(key);url.searchParams.set('view','customers');url.searchParams.set('contacts_tenant',String(profile.member.tenant_id).toLowerCase());if(source)url.searchParams.set('contacts_source',source);if(query)url.searchParams.set('contacts_search',query);if(offset)url.searchParams.set('contacts_offset',String(offset));if(row.kind==='native_contact')url.searchParams.set('contact_id',row.id);else if(legacyDealId)url.searchParams.set('deal_id',legacyDealId);else url.searchParams.set('contacts_entry',row.key);navigating=true;history.pushState({...history.state,view:'customers',contactsCard:true,contactsTenant:String(profile.member.tenant_id).toLowerCase()},'',url);window.tenantAppNavigate?.('customers',false);navigating=false;return true;}
function listingPath(extra={}){const params=new URLSearchParams({listing:'1',limit:String(limit),offset:String(offset),...extra});if(source&&!params.has('source'))params.set('source',source);if(query&&!params.has('search'))params.set('search',query);return '/api/platform/crm/native/contacts?'+params}
async function refresh(value,force=false){if(active()&&visible()&&!checkBinding())return false;if(value!==undefined&&String(value)!==query){query=String(value).slice(0,120);offset=0}if(!active()||!visible())return false;const s=scope(),key=JSON.stringify([s.epoch,s.owner,source,query,offset]);if(flight?.key===key)return flight.promise;if(!force&&page&&key===loadedKey&&Date.now()-loadedAt<30000){render();return true}const revision=++listRevision,token={key,promise:null};if(key!==loadedKey)page=null;readState='loading';readError='';render();token.promise=(async()=>{try{const data=await api(listingPath(),{},s);if(!current(s)||revision!==listRevision||!visible()||!checkBinding())return false;if(!Array.isArray(data.data)||!Array.isArray(data.sources)||!['native','kommo','all'].includes(data.source)||!Number.isInteger(data.total))throw Error('Invalid directory response');page=data;source=data.source;offset=data.offset;limit=data.limit;readState='ready';loadedKey=JSON.stringify([s.epoch,s.owner,source,query,offset]);loadedAt=Date.now();if(!listURL())return false;render();return true}catch(error){if(error.stale||!current(s)||revision!==listRevision)return false;if([401,403,404,409].includes(error.status))page=null;readState='error';readError=t(error.status===403?'denied':error.status===404?'cardError':error.status===409?'cardError':page?'stale':'error');render();return false}finally{if(flight===token)flight=null}})();flight=token;return token.promise}
function ensureCard(){return window.tenantContactsBridge.ensureCard()}
function cardCurrent(token){return !bindingProblem()&&card===token&&token.revision===cardRevision&&current(token.scope)&&ownedCard()&&(!token.isCurrent||token.isCurrent())}
function cardShell(row,push,legacyDealId,isCurrent){if(isCurrent&&!isCurrent()||!checkBinding()||push&&!writeCardRoute(row,legacyDealId))return null;resetEmbeddedEditor();card?.dialogue?.dispose();const modal=ensureCard(),token={historyContext:window.tenantCrmSyncHistory?.capture(),revision:++cardRevision,scope:scope(),row,legacyDealId,isCurrent,opener:document.activeElement,route:location.href,tab:'general'};card=token;modal.dataset.contactsDirectoryOwner=String(token.revision);modal.dataset.type=row.kind==='native_contact'?'contact':'contact_history';modal.dataset.id=row.id||'';modal.querySelector('[data-contact-actions]')?.remove();modal.classList.add('show');$('nativeEntityTitle').textContent=row.display_name||row.contact_name||row.lead_name||t('title');$('nativeEntityBody').innerHTML='<p id="contactsCardStatus" role="status">'+esc(t('loading'))+'</p>';modal.querySelector('[data-native-card-edit]').hidden=true;modal.querySelector('[data-native-card-archive]').hidden=true;return token}
function closeCard(){if(!ownedCard())return;if(formState?.embedded)return closeForm();const token=card,modal=$('nativeEntityCard');token.dialogue?.dispose();modal.removeAttribute('data-contact-return-to-origin');routeRevision++;cardRevision++;card=null;modal.querySelector('[data-contact-actions]')?.remove();modal.classList.remove('show');$('nativeEntityBody').replaceChildren();$('nativeEntityTitle').textContent='';delete modal.dataset.contactsDirectoryOwner;if(token.isCurrent){if(current(token.scope)&&token.isCurrent()&&token.opener?.isConnected)token.opener.focus({preventScroll:true});return}if(history.state?.contactsCard){history.back()}else{const url=new URL(location.href);for(const key of ['contact_id','contacts_entry','deal_id','contacts_tenant'])url.searchParams.delete(key);const historyState={...history.state,contactsCard:false};delete historyState.contactsTenant;history.replaceState(historyState,'',url)}if(current(token.scope)&&visible()){const button=[...$('customersList').querySelectorAll('[data-contact-open]')].find(node=>node.dataset.contactOpen===token.row.key);const target=token.opener?.isConnected?token.opener:button||$('contactsTitle');target?.focus({preventScroll:true})}}
function sourceCard(row){return '<p id="contactsCardSource">'+esc(row.kind==='legacy_deal_context'?t('context'):t(row.kind==='native_contact'?'native':'kommo'))+'</p>'+(row.kind!=='native_contact'?'<p>'+esc(t(row.kind==='legacy_deal_context'?'contextHistorical':'historical'))+'</p><p>'+esc(t(row.kind==='legacy_deal_context'?'contextHelp':'readOnly'))+'</p>':'')}
function primaryCard(row){return sourceCard(row)+(window.tenantCompanyPriorityBadge?.(row.new_companies)||'')+'<div class="meta"><div><b>'+t('name')+'</b>'+esc(row.display_name||row.contact_name||row.lead_name||'—')+'</div><div><b>'+t('phone')+'</b>'+esc(row.phone||t('noPhone'))+'</div><div><b>'+t('email')+'</b>'+esc(row.email||t('noEmail'))+'</div><div><b>'+t('company')+'</b>'+esc(row.company_name||t('noCompany'))+'</div></div>'}
async function openEntry(row,{push=true,legacyDealId=null,isCurrent}={}){if(!row||!active())return false;if(push)routeRevision++;if(row.kind==='native_contact')return openNative(row.id,{push,isCurrent});const token=cardShell(row,push,legacyDealId,isCurrent);if(!token)return false;try{const result=await api(listingPath({source:'kommo',search:'',offset:'0',...(legacyDealId?{legacy_deal_id:legacyDealId}:{row_key:row.key})}),{},token.scope);if(!cardCurrent(token))return false;const saved=result.data?.[0];if(!saved||saved.key!==row.key||!['kommo_contact','legacy_deal_context'].includes(saved.kind))throw Error('Directory target changed');token.row=saved;$('nativeEntityTitle').textContent=saved.display_name||saved.contact_name||saved.lead_name||t('title');$('nativeEntityBody').innerHTML=primaryCard(saved);$('nativeEntityBody').tabIndex=-1;$('nativeEntityBody').focus({preventScroll:true});return true}catch(error){if(cardCurrent(token))$('nativeEntityBody').innerHTML='<p id="contactsCardStatus" role="alert">'+esc(t('cardError'))+'</p>';return false}}
async function nativeRights(s){const createOnly=profile?.capabilities?.actions?.customers?.view===false&&profile?.capabilities?.actions?.customers?.create===true;const hidden=profile?.capabilities?.hidden_module_pages?.includes('customers');const query=createOnly||hidden?'operation_rights=1':'listing=1&source=native&limit=1';const data=await api('/api/platform/crm/native/contacts?'+query,{},s);return data.actions||{}}
function mountCallHistory(token){
 const body=$('nativeEntityBody'),tabs=body?.querySelector('.crm-relation-tabs');
 if(!body||!tabs||token.row.moizvonki_enabled!==true||tabs.querySelector('[data-contact-tab=calls]'))return;
 const lang=window.tenantI18n?.language||'en';
 const l=({ru:['Звонки','Звонков пока нет','Не удалось загрузить звонки','Входящий','Исходящий','Пропущенный','Прослушать','Ещё'],
   az:['Zənglər','Hələ zəng yoxdur','Zəngləri yükləmək olmadı','Gələn','Gedən','Buraxılmış','Dinlə','Daha çox'],
   en:['Calls','No calls yet','Could not load calls','Incoming','Outgoing','Missed','Play recording','More']})[lang];
 const tab=document.createElement('button'),panel=document.createElement('section'),status=document.createElement('p'),list=document.createElement('div'),more=document.createElement('button');
 tab.dataset.contactTab='calls';tab.type='button';tab.textContent=l[0];panel.dataset.contactPanel='calls';panel.hidden=true;tabs.append(tab);body.append(panel);
 status.setAttribute('role','status');more.hidden=true;more.className='outline';more.type='button';more.textContent=l[7];panel.append(status,list,more);
 const seen=new Set();let next=null,busy=false,loaded=false;
 async function pageCalls(before){
  if(busy||!cardCurrent(token))return;
  busy=true;more.disabled=true;status.textContent=t('loading');
  try{
   const q=new URLSearchParams(before?{before_at:before[0],before_id:before[1]}:{});
   const path='/api/platform/moizvonki/contacts/'+encodeURIComponent(token.row.id)+'/calls?'+q;
   const data=await api(path,{},token.scope);if(!cardCurrent(token))return;
   if(!before){seen.clear();list.replaceChildren();}
   for(const call of data.calls||[]){
    if(!uuid(call.id)||seen.has(call.id)||!['incoming','outgoing'].includes(call.direction))continue;
    seen.add(call.id);const row=document.createElement('div'),label=document.createElement('p'),when=new Date(call.occurred_at);
    row.className='crm-relation-row';
    label.textContent=[call.direction==='incoming'?l[3]:l[4],call.status==='missed'?l[5]:null,
     Number.isFinite(+when)?when.toLocaleString():null,Number.isInteger(call.duration_seconds)?call.duration_seconds+' s':null].filter(Boolean).join(' · ');
    row.append(label);
    if(call.recording_available===true){
     const play=document.createElement('button');play.type='button';play.className='outline';play.textContent=l[6];
     play.onclick=()=>{if(!cardCurrent(token))return;const audio=document.createElement('audio');audio.controls=true;audio.preload='none';
      const q=new URLSearchParams({contact_id:String(token.row.id)});
      audio.src=scopedURL('/api/platform/moizvonki/calls/'+encodeURIComponent(call.id)+'/audio?'+q,token.scope);
      play.replaceWith(audio);void audio.play().catch(()=>{});};
     row.append(play);
    }
    list.append(row);
   }
   next=Array.isArray(data.next_before)?data.next_before:null;more.hidden=!next;loaded=true;status.textContent=seen.size?'':l[1];
  }catch(error){if(cardCurrent(token)){if([401,403,404,409].includes(error.status)){list.replaceChildren();seen.clear();next=null;more.hidden=true;}status.textContent=l[2];}}
  finally{busy=false;more.disabled=false;}
 }
 tab.onclick=()=>{
  if(!cardCurrent(token))return;
  body.querySelector('[data-contact-sync-panel]')?.remove();
  token.tab='calls';
  body.querySelectorAll('[data-contact-tab]').forEach(node=>node.classList.toggle('active',node===tab));
  body.querySelectorAll('[data-contact-panel]').forEach(node=>node.hidden=node!==panel);
  body.querySelector('[data-contact-panel=dialogs]')?.dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:'calls'}}));
  if(!loaded)void pageCalls(null);
 };
 more.onclick=()=>{if(next)void pageCalls(next);};
}
function renderNativeTabs(token){
 const body=$('nativeEntityBody');
 const badge=token.row.kind==='native_contact' ? window.tenantCompanyPriorityBadge?.(token.row.new_companies) : '';
 body.innerHTML=(badge||'')+'<div class="crm-relation-tabs">'+['general','companies','deals','dialogs'].map(key=>
  '<button type="button" data-contact-tab="'+key+'" '+(key==='general'?'class="active"':'disabled')+'>'+t(key)+'</button>').join('')+'</div>'+
  ['general','companies','deals','dialogs'].map(key=>'<section data-contact-panel="'+key+'" '+(key==='general'?'':'hidden')+'></section>').join('');
 const head=ensureCard().querySelector('.modal-head');
 head.querySelector('[data-contact-actions]')?.remove();
 const actions=document.createElement('div');actions.className='crm-header-actions';actions.dataset.contactActions='';
 actions.innerHTML='<details><summary aria-label="'+esc(t('technical'))+'">⋯</summary><div data-contact-menu></div></details>'+
  '<button type="button" class="primary" data-contact-save>'+t('save')+'</button><button type="button" class="outline" data-contact-close>'+t('close')+'</button>';
 head.append(actions);
 actions.querySelector('[data-contact-save]').dataset.crmHeaderSave='';
 actions.querySelector('[data-contact-close]').dataset.crmHeaderClose='';
 actions.querySelector('[data-contact-save]').onclick=()=> $('nativeContactForm').requestSubmit();
 actions.querySelector('[data-contact-close]').onclick=()=>closeCard();
 body.querySelectorAll('[data-contact-tab]').forEach(button=>button.onclick=()=>{
  if(!cardCurrent(token)||button.disabled)return;
  body.querySelector('[data-contact-sync-panel]')?.remove();
  token.tab=button.dataset.contactTab;
  body.querySelectorAll('[data-contact-tab]').forEach(node=>node.classList.toggle('active',node===button));
  body.querySelectorAll('[data-contact-panel]').forEach(panel=>panel.hidden=panel.dataset.contactPanel!==token.tab);
  if(token.tab!=='general'&&!token.loaded.has(token.tab))loadTab(token,token.tab);
  body.querySelector('[data-contact-panel=dialogs]').dispatchEvent(new CustomEvent('deal-pane-changed',{detail:{selected:token.tab==='dialogs'?'dialog':token.tab}}));
 });
 token.loaded=new Set();
 return body.querySelector('[data-contact-panel=general]');
}
const contactCreateCopy=()=>({
 ru:{task:'Создать задачу',appeal:'Создать обращение',taskSaved:'Задача создана',appealSaved:'Обращение создано',open:'Открыть'},
 az:{task:'Tapşırıq yarat',appeal:'Müraciət yarat',taskSaved:'Tapşırıq yaradıldı',appealSaved:'Müraciət yaradıldı',open:'Aç'},
 en:{task:'Create task',appeal:'Create case',taskSaved:'Task created',appealSaved:'Case created',open:'Open'}
}[window.tenantI18n?.language]||{task:'Create task',appeal:'Create case',taskSaved:'Task created',appealSaved:'Case created',open:'Open'});
function renderContactCreation(token){
 const body=$('nativeEntityBody'),tabs=body?.querySelector('.crm-relation-tabs');
 if(!tabs||document.querySelector('#contactCaseComposer[open]'))return;
 body.querySelector('[data-contact-creation-host]')?.remove();
 if(token.row.kind!=='native_contact'||!uuid(token.row.id)||token.row.actions?.view===false||
    $('nativeTaskModal')?.classList.contains('show')||document.querySelector('#contactCaseComposer[open]'))return;
 const task=window.tenantTaskFlow,support=window.tenantSupportInbox,copy=contactCreateCopy();
 const createTask=window.tenantTaskBridge?.canCreateCustomer()===true&&typeof task?.createForNativeContact==='function';
 const createAppeal=support?.canCreateCustomer?.()===true;
 if(!createTask&&!createAppeal)return;
 const host=document.createElement('section'),actions=document.createElement('div'),status=document.createElement('p');
 host.dataset.contactCreationHost='';actions.className='crm-relation-tabs';status.setAttribute('role','status');status.hidden=true;
 host.append(actions,status);tabs.before(host);
 const valid=()=>cardCurrent(token);
 function report(message){if(!valid())return;const target=body.querySelector('[data-contact-creation-host] [role=status]');if(target){target.hidden=false;target.textContent=message;}}
 function received(label,id,kind,readable=true){
  if(!valid())return;
  token.creationReceipt={id,kind,readable};
  report(label);
  const module=kind==='task'?'tasks':'support',cap=profile?.capabilities;
  if(!readable||!uuid(id)||cap?.hidden_module_pages?.includes(module)||cap?.pages?.[module]===false||
     cap?.actions?.[module]?.view===false)return;
  const link=document.createElement('a');link.textContent=copy.open;
  const params=new URLSearchParams(kind==='task'?{view:'tasks',task_id:id,task_source:'native',task_tenant:profile.member.tenant_id}:{view:'support',support_ticket_id:id});
  link.href='/app?'+params;
  body.querySelector('[data-contact-creation-host] [role=status]')?.append(' · ',link);
 }
 function action(kind,handler){
  const button=document.createElement('button');button.type='button';button.className='outline';
  button.dataset[kind==='task'?'contactCreateTask':'contactCreateAppeal']='';button.textContent=copy[kind];
  button.onclick=async()=>{
   if(!valid()||button.disabled)return;
   button.disabled=true;
   try{if(await handler(button)===false)report(t('limited'));}
   catch(error){report(error.message||t('saveError'));}
   finally{if(valid())button.disabled=false;}
  };actions.append(button);
 }
 if(token.creationReceipt){
  const {id,kind,readable}=token.creationReceipt;
  received(kind==='task'?copy.taskSaved:copy.appealSaved,id,kind,readable);
 }
 if(createTask)action('task',async button=>{
  const modal=$('nativeEntityCard');
  const opened=await task.createForNativeContact({id:token.row.id,display_name:token.row.display_name,phone:token.row.phone},valid,result=>{
   if(!valid())return;
   modal.classList.add('show');button.focus();
   if(result)received(copy.taskSaved,result.id,'task',result.capabilities?.view!==false);
  });
  if(opened&&valid())modal.classList.remove('show');
  return !!opened;
 });
 if(createAppeal)action('appeal',()=>support.openCustomerComposer(token.row,valid,result=>{
  if(result)received(copy.appealSaved,result.id,'appeal');
 }));
}
function enableRelatedTabs(token){
 mountCallHistory(token);
 const body=$('nativeEntityBody');
 body.querySelectorAll('[data-contact-tab]').forEach(button=>button.disabled=false);
 renderContactMenu(token);
 renderContactCreation(token);
}
function renderContactMenu(token){
 const body=$('nativeEntityBody'),menu=ensureCard().querySelector('[data-contact-menu]');
 menu.replaceChildren();
 if(token.row.actions?.archive===true){
  const archive=document.createElement('button');archive.type='button';archive.dataset.contactArchive='';
  archive.textContent=t('archive');archive.onclick=()=>void archiveCurrent();menu.append(archive);
 }
 if(!token.historyContext||!uuid(token.row.id)||token.row.actions?.view===false)return;
 const history=document.createElement('button');history.type='button';history.dataset.contactSyncHistory='';
 history.textContent=({ru:'История синхронизации',az:'Sinxronizasiya tarixçəsi',en:'Synchronization history'})[window.tenantI18n?.language]||'Sinxronizasiya tarixçəsi';
 history.onclick=()=>{
  if(!cardCurrent(token))return;
  body.querySelector('[data-contact-sync-panel]')?.remove();
  const panel=document.createElement('section');panel.dataset.contactSyncPanel='';
  const close=document.createElement('button');close.type='button';close.className='outline';close.textContent=t('close');
  close.onclick=()=>{panel.remove();menu.closest('details').querySelector('summary').focus();};
  panel.append(close);body.append(panel);
  window.tenantCrmSyncHistory.mount({type:'contact',id:token.row.id,parent:panel,
   context:token.historyContext,current:()=>cardCurrent(token),readable:true});
  if(!panel.querySelector('[data-sync-history]')){panel.remove();return;}
  menu.closest('details').open=false;
  close.focus({preventScroll:true});panel.scrollIntoView?.({block:'nearest'});
 };
 menu.append(history);
}
async function openNative(id,{push=true,isCurrent,editOnOpen=false,returnToOrigin=editOnOpen,onEdited}={}){
 if(!uuid(id)||!active())return false;
 if(push)routeRevision++;
 for(const id of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(id).disabled=true;
 $('nativeContactForm').querySelector('[type=submit]').disabled=true;
 id=String(id).toLowerCase();
 const token=cardShell({key:'native:'+id,id,kind:'native_contact',source:'native'},push,null,isCurrent);
 if(!token)return false;
 ensureCard().toggleAttribute('data-contact-return-to-origin',returnToOrigin||!!isCurrent);
 try{
  const result=await api('/api/platform/crm/native/contacts/'+id+'?section=main',{},token.scope);
  if(!cardCurrent(token))return false;
  const row=result.data;
  if(!row||String(row.id).toLowerCase()!==id)throw Error('Contact target changed');
  token.row={...token.row,...row};
  $('nativeEntityTitle').textContent=row.display_name;
  const panel=renderNativeTabs(token);
  enableRelatedTabs(token);
  return openForm('edit',id,{isCurrent,returnToOrigin,onSaved:onEdited,embedded:panel,verifiedRow:token.row,allowReadOnly:true});
 }catch(error){
  if(cardCurrent(token))$('nativeEntityBody').innerHTML='<p id="contactsCardStatus" role="alert">'+esc(t('cardError'))+'</p>';
  return false;
 }
}
async function loadTab(token,key){
 const panel=$('nativeEntityBody').querySelector('[data-contact-panel='+key+']');
 token.loaded.add(key);
 if(key==='dialogs'&&window.tenantDealDialogue){
  token.dialogue=window.tenantDealDialogue.mount({
   panel,chat:document.createElement('div'),modal:ensureCard(),member:profile.member,
   current:()=>cardCurrent(token),api:(path,options)=>api(path,options,token.scope),
   openExternal:route=>{
    if(!cardCurrent(token)||closeCard()===false)return;
    window.tenantAppNavigate?.('dialogs',true);
    void window.tenantOperator?.openDialog(route);
   },
   loadRelated:async (signal,before)=>{
    const query=new URLSearchParams({section:'dialogs'});
    if(before)query.set('tiktok_before',JSON.stringify(before));
    const data=await api('/api/platform/crm/native/contacts/'+token.row.id+'?'+query,{signal},token.scope);
    return {dialogs:data.data,next_page:data.next_tiktok_before};
   }
  });
  return;
 }
 panel.textContent=t('loading');
 if(key==='companies'){await renderCompanyTab(token,panel);return;}
 try{
  const result=await api('/api/platform/crm/native/contacts/'+token.row.id+'?section='+key,{},token.scope);
  if(!cardCurrent(token)||!panel.isConnected)return;
  panel.replaceChildren();
  for(const item of [...(result.data||[]),...(result.orders||[])]){
   const button=document.createElement('button');button.type='button';button.className='outline';
   button.textContent=item.title||item.customer_name||item.channel_name||item.id;
   button.onclick=()=>{
    if(!cardCurrent(token)||closeCard()===false)return;
    if(key==='dialogs'){window.tenantAppNavigate?.('dialogs',true);void window.tenantOperator?.openDialog(item);}
    else if(item.kind==='order')window.tenantHotOrders?.openCard?.(item.id);
    else window.tenantContactsBridge.openEntity('deal',item.id);
   };
   const row=document.createElement('div');row.className='crm-relation-row';row.append(button);panel.append(row);
   if(key==='deals'&&item.kind!=='order'&&contactRelationAllowed(token.row.actions,'deal')){
    const unlink=document.createElement('button');unlink.type='button';unlink.className='outline';
    unlink.dataset.contactUnlinkDeal=item.id;unlink.textContent=t('unlink');
    unlink.onclick=()=>void dealRelation(token,item.id,null);row.append(unlink);
   }
  }
  if(key==='deals')window.tenantTaskFlow?.renderRelated?.(panel,result.tasks,{kind:'contact',id:token.row.id});
  if(!panel.childNodes.length)panel.textContent=key==='deals'?t('noDeals'):'—';
  if(key==='deals'&&contactRelationAllowed(token.row.actions,'deal')){
   const search=document.createElement('form');
   search.dataset.contactDealSearch='';
   search.innerHTML='<input type="search" maxlength="120" aria-label="'+esc(t('deals'))+'">'+
    '<button type="submit" class="outline">'+esc(t('search'))+'</button>';
   const fields=document.createElement('div'),notice=document.createElement('p');
   notice.setAttribute('role','status');
   panel.append(search,notice,fields);
   const input=search.querySelector('input'),submit=search.querySelector('button');
   search.onsubmit=async event=>{
    event.preventDefault();
    if(!cardCurrent(token)||!panel.isConnected||submit.disabled)return;
    submit.disabled=true;fields.replaceChildren();notice.textContent=t('loading');
    try{
     const query=new URLSearchParams({search:input.value.trim(),limit:'30'});
     const options=await api('/api/platform/crm/native/deals?'+query,{},token.scope);
     if(!cardCurrent(token)||!panel.isConnected)return;
     const select=document.createElement('select');select.dataset.contactDealSelect='';
     select.setAttribute('aria-label',t('deals'));
     select.append(new Option(t('deals'),''));
     for(const item of options.deals||[]){
      if(!item.contact_id)select.append(new Option(item.title,item.id));
     }
     notice.textContent=select.options.length>1?'':t('noMatches');
     const link=document.createElement('button');link.type='button';link.className='outline';
     link.dataset.contactLinkDeal='';link.textContent=t('assign');
     link.onclick=()=>{if(select.value)void dealRelation(token,select.value,token.row.id);};
     fields.append(select,link);
    }catch(error){if(cardCurrent(token)&&panel.isConnected)notice.textContent=t('relatedError');}
    finally{submit.disabled=false;}
   };
  }
 }catch(error){if(cardCurrent(token)&&panel.isConnected){token.loaded.delete(key);panel.innerHTML='<p data-contact-related-status role="status">'+esc(t(error.status===403?'relatedDenied':'relatedError'))+'</p>';}}
}
function contactRelationAllowed(actions,kind,unlink=false){return actions.scoped_relations===true?actions.update===true:kind==='deal'?actions.update_deals===true:actions[unlink?'archive':'assign']===true}
function companyCommand(actions,contact,company,unlink){return actions.scoped_relations===true?{path:'/api/platform/crm/native/contacts/'+contact,body:{action:unlink?'unlink_company':'link_company',company_id:company}}:{path:'/api/platform/crm/native/companies/'+company,body:{action:unlink?'unlink_contact':'link_contact',entity_id:contact}}}
async function dealRelation(token,id,contactId){if(!cardCurrent(token)||!contactRelationAllowed(token.row.actions,'deal')||!uuid(id)||!confirm(t('dealLinkConfirm')))return;try{if(token.row.actions.scoped_relations===true){await api('/api/platform/crm/native/contacts/'+token.row.id,{method:'POST',body:JSON.stringify({action:contactId?'link_deal':'unlink_deal',deal_id:id})},token.scope)}else{const result=await api('/api/platform/crm/native/deals/'+id,{},token.scope);if(!cardCurrent(token))return;const row=result.deal,body={title:row.title,pipeline_id:row.pipeline_id,stage_id:row.stage_id,contact_id:contactId,responsible_id:row.responsible_id||null,channel_id:row.channel_id||null,conversation_id:row.conversation_id||'',description:row.description||''};await api('/api/platform/crm/native/deals/'+id,{method:'POST',body:JSON.stringify(body)},token.scope)}if(cardCurrent(token))await loadTab(token,'deals')}catch(error){if(cardCurrent(token))$('nativeEntityBody').insertAdjacentHTML('beforeend','<p role="alert">'+esc(t(error.code==='scoped_relation_sync_not_configured'?'syncRelationBlocked':'saveError'))+'</p>')}}
function restoreFormFocus(state){if(current(state.scope)){const opener=state.opener?.isConnected?state.opener:[...$('customersList').querySelectorAll('[data-contact-edit]')].find(node=>node.dataset.contactEdit===state.id)||$('nativeContactCreate');(opener?.hidden?$('contactsTitle'):opener)?.focus({preventScroll:true})}}
function closeForm(force=false){if(!formState)return true;const state=formState;if(!force&&$('nativeContactForm').dataset.dirty==='true'){
 const form=$('nativeContactForm'),ask=window.tenantUnsavedClose?.ask;
 if(ask){ask({current:()=>formCurrent(state),canSave:()=>!form.querySelector('[type=submit]').disabled,
  save:()=>{state.exitAfterSave=true;form.requestSubmit();},discard:()=>closeForm(true)});return false;}
 if(!confirm(t('discard')))return false;
}formRevision++;formState=null;if(state.embedded){detachContactEditor();resetForm();closeCard();return true;}$('nativeContactModal').classList.remove('show');resetForm();if(state.previousCard&&card===state.previousCard&&ownedCard()&&cardCurrent(state.previousCard)&&(visible()||state.previousCard.isCurrent)&&state.phase!=='complete'&&!state.returnToOrigin)$('nativeEntityCard').classList.add('show');if(state.returnToOrigin&&state.previousCard&&card===state.previousCard&&ownedCard())closeCard();else restoreFormFocus(state);$('nativeContactModal').removeAttribute('data-contact-return-to-origin');$('nativeContactModal').removeAttribute('data-deal-link-editor');state.onClose?.();return true}
function configureContactEditorDeletion(state){
 const modal=$('nativeContactModal');
 let button=modal.querySelector('[data-crm-editor-delete]');
 if(!button){button=document.createElement('button');button.type='button';button.dataset.crmEditorDelete='';modal.querySelector('.modal-card').append(button);}
 button.hidden=state?.mode!=='edit'||state.actions?.archive!==true;button.disabled=false;
 button.onclick=async()=>{
  if(!state||!formCurrent(state)||button.hidden||button.disabled||!confirm(t('archiveConfirm'))||!formCurrent(state))return;
  button.disabled=true;
  try{
   await api('/api/platform/crm/native/contacts/'+state.id,{method:'POST',body:JSON.stringify({action:'archive'})},state.scope);
   if(!formCurrent(state))return;
   message=t('archived');closeForm(true);
   if(ownedCard()&&card?.row?.id===state.id)closeCard();
   if(document.querySelector('#view-customers.active'))void refresh(undefined,true);
  }catch(error){
   if(formCurrent(state)){const status=$('nativeContactModalError');status.textContent=error.message;status.classList.add('show');}
  }finally{if(formCurrent(state))button.disabled=false;}
 };
}
async function openForm(mode,id,initial=null){if(!active()||!checkBinding()||mode==='edit'&&!uuid(id))return false;
if(!initial?.embedded&&!initial?.dealOrigin&&mode==='edit'&&!initial)return openNative(id);
if(!initial?.embedded&&!initial?.dealOrigin&&mode==='create'&&!initial){
 const token=cardShell({kind:'native_contact'},false,null,null);
 if(!token)return false;
 initial={embedded:renderNativeTabs(token),newCard:true};
}
const s=scope(),state={revision:++formRevision,scope:s,mode,id:mode==='edit'?String(id).toLowerCase():crypto.randomUUID(),phase:'unsaved',unknown:false,originCurrent:initial?.isCurrent,returnToOrigin:initial?.returnToOrigin===true,requireEmptyPhone:mode==='edit'&&Object.hasOwn(initial||{},'phone'),onSaved:initial?.onSaved,onClose:initial?.onClose,opener:document.activeElement,companyLoaded:false,previousCompany:'',command:null,embedded:!!initial?.embedded,newCard:!!initial?.newCard,dealOrigin:initial?.dealOrigin===true,previousCard:!initial?.dealOrigin&&ownedCard()?card:null};if(state.embedded)moveContactEditor(initial.embedded);else if(state.previousCard)$('nativeEntityCard').classList.remove('show');formState=state;configureContactEditorDeletion(null);if(initial?.dealOrigin===true)$('nativeContactModal').setAttribute('data-deal-link-editor','');$('nativeContactModal').toggleAttribute('data-contact-return-to-origin',state.returnToOrigin);resetForm();for(const field of ['nativeContactName','nativeContactPhone','nativeContactEmail','nativeContactCompany'])$(field).disabled=true;$('nativeContactId').value=state.id;if(!state.embedded){const modal=$('nativeContactModal');modal.style.removeProperty('display');modal.removeAttribute('inert');modal.classList.add('show')}translate();$('nativeContactForm').querySelector('[type=submit]').disabled=true;try{const rights=initial?.verifiedRow?.actions||await nativeRights(s);if(!formCurrent(state))return false;state.actions=rights;if(rights[mode==='edit'?'update':'create']!==true&&!(mode==='edit'&&initial?.allowReadOnly))throw Object.assign(Error('forbidden'),{status:403});if(mode==='edit'){const result=initial?.verifiedRow?{data:initial.verifiedRow}:await api('/api/platform/crm/native/contacts/'+state.id,{},s);if(!formCurrent(state))return false;const row=result.data;if(!row||String(row.id).toLowerCase()!==state.id)throw Error('Contact target changed');$('nativeContactName').value=row.display_name;$('nativeContactPhone').value=row.phone||'';$('nativeContactEmail').value=row.email||'';state.previousCompany=String(row.company_id||'');state.actions={...rights,...(row.actions||{})};if(state.actions.update!==true){
 if(!initial?.allowReadOnly)throw Object.assign(Error('forbidden'),{status:403});
 setupCompanyPicker(state,row);
 $('nativeContactCompany').replaceChildren(new Option(row.company_name||t('noCompany'),state.previousCompany));
 $('nativeContactForm').querySelector('[type=submit]').hidden=true;
 return true;
 }}configureContactEditorDeletion(state);
setupCompanyPicker(state,initial?.verifiedRow);
if(!formCurrent(state))return false;
if(initial&&Object.hasOwn(initial,'phone')){
 if(state.requireEmptyPhone&&$('nativeContactPhone').value.trim()){closeForm(true);return false}
 $('nativeContactPhone').value=initial.phone;
 if(mode==='create')$('nativeContactName').value=initial.name||'';
 $('nativeContactForm').dataset.dirty='true';
}
for(const field of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(field).disabled=false;$('nativeContactForm').querySelector('[type=submit]').disabled=false;$('nativeContactName').focus({preventScroll:true});return true}catch(error){if(!error.stale&&s.epoch===epoch&&s.owner===identity(profile)&&(error.status===403||error.status===409)){await proveAccess(state);return false}if(formCurrent(state)){$('nativeContactModalError').textContent=t(error.status===403?'limited':'cardError');$('nativeContactModalError').classList.add('show')}return false}}
function setupCompanyPicker(state,row){
 const select=$('nativeContactCompany'),label=select.closest('label');
 select.hidden=true;label.hidden=true;
 select.replaceChildren(new Option(row?.company_name||t('noCompany'),state.previousCompany));
 if(!state.embedded)return;
 const panel=document.createElement('section');panel.id='contactCompanyPicker';label.after(panel);
 const list=document.createElement('div'),results=document.createElement('div'),status=document.createElement('p');
 const heading=document.createElement('h3');heading.textContent=t('companies');
 status.setAttribute('role','status');panel.append(heading,list,status);
 const token=state.previousCard;
 const writable=state.actions?.update===true;
 let busy=false;
 async function changeCompany(id,unlink){
  if(!formCurrent(state)||state.mode!=='edit'||busy||!writable)return;
  busy=true;
  panel.querySelectorAll('button').forEach(button=>button.disabled=true);
  try{
   const response=await api('/api/platform/crm/native/contacts/'+state.id,{method:'POST',
    body:JSON.stringify({action:unlink?'detach_company':'attach_company',company_id:id})},state.scope);
   if(!formCurrent(state))return;
   const data=response.data;
   token.row={...token.row,...data,company_name:data.companies.find(company=>company.id===data.company_id)?.name||''};
   state.previousCompany=data.company_id||'';state.selectedCompany=state.previousCompany;
   token.loaded.delete('companies');
   renderCompanies();
  }catch(error){if(formCurrent(state))status.textContent=error.message;}
  finally{busy=false;panel.querySelectorAll('button').forEach(button=>button.disabled=false);}
 }
 function renderCompanies(){
  list.replaceChildren();
  for(const company of token.row.companies||[]){
   const line=document.createElement('div');line.className='crm-relation-row';line.textContent=company.name;
   if(writable){
    const unlink=document.createElement('button');unlink.type='button';unlink.textContent=t('unlink');
    unlink.onclick=()=>void changeCompany(company.id,true);line.append(unlink);
   }
   list.append(line);
  }
  if(!list.childNodes.length)list.textContent=t('noCompany');
 }
 renderCompanies();
 if(state.mode!=='edit'||!writable||!operatorLinkAllowed())return;
 const input=document.createElement('input');input.type='search';input.placeholder=t('company');input.setAttribute('aria-label',t('company'));
 panel.append(input,results);
 let timer,revision=0;
 input.oninput=()=>{
  clearTimeout(timer);results.replaceChildren();
  const search=input.value.trim(),stamp=++revision;
  if(search.length<2){status.textContent='';return;}
  timer=setTimeout(async()=>{
   try{
    const data=await operatorCommand(state.scope,'accounts',{search});
    if(!formCurrent(state)||stamp!==revision)return;
    for(const match of data.accounts||[]){
     const button=document.createElement('button');button.type='button';button.textContent=match.account;
     button.onclick=async()=>{
      button.disabled=true;
      try{
       const data=await operatorCommand(state.scope,'accounts',{action:'add_account_company',account_id:match.account});
       if(!formCurrent(state)||stamp!==revision)return;
       const company=data.account_company?.company;
       if(!uuid(company?.id))throw Error(t('companyError'));
       await changeCompany(company.id,false);results.replaceChildren();input.value='';
      }catch(error){if(formCurrent(state)&&stamp===revision)status.textContent=error.message;}
      finally{button.disabled=false;}
     };
     results.append(button);
    }
    status.textContent=results.childNodes.length?'':t('noMatches');
   }catch(error){if(formCurrent(state)&&stamp===revision)status.textContent=error.message;}
  },220);
 };
}
function checkButton(state){let button=$('contactsCheckSave');if(!button){button=document.createElement('button');button.id='contactsCheckSave';button.type='button';button.className='outline';$('nativeContactModalError').after(button)}button.textContent=t('checkSave');button.onclick=async()=>{if(!formCurrent(state))return;button.disabled=true;try{const data=await api('/api/platform/crm/native/contacts/'+state.id,{},state.scope);if(!formCurrent(state))return;const row=data.data,command=state.command;if(!row||String(row.id).toLowerCase()!==state.id||row.display_name!==command.name||String(row.phone||'')!==String(command.phone||'')||String(row.email||'')!==String(command.email||''))throw Error('Saved fields differ');state.savedContact=row;state.phase='contact_saved';state.unknown=false;if(state.selectedCompany===state.previousCompany){button.remove();await saved(state);return}$('nativeContactModalError').textContent=t('partial');$('nativeContactForm').querySelector('[type=submit]').disabled=false;button.remove()}catch(error){if(!formCurrent(state))return;if(error.status===404&&state.mode==='create'){state.unknown=false;state.retryCommand=true;$('nativeContactModalError').textContent=t('notSaved');$('nativeContactForm').querySelector('[type=submit]').textContent=t('retrySave');$('nativeContactForm').querySelector('[type=submit]').disabled=false;button.remove()}else{button.disabled=false;$('nativeContactModalError').textContent=t('unknown')}}}}
async function saveForm(event){event.preventDefault();const state=formState,form=$('nativeContactForm'),button=form.querySelector('[type=submit]');if(!state||!formCurrent(state)||button.disabled||state.unknown||state.blocked)return;button.disabled=true;button.dataset.saving='true';$('nativeContactModalError').textContent='';try{if(state.phase==='unsaved'){if(!state.retryCommand)state.command=Object.freeze({name:$('nativeContactName').value.trim(),phone:$('nativeContactPhone').value.trim(),email:$('nativeContactEmail').value.trim()});if(!state.retryCommand)state.selectedCompany=state.companyLoaded?$('nativeContactCompany').value:state.previousCompany;if(state.selectedCompany!==state.previousCompany&&!contactRelationAllowed(state.actions,'company',true))throw Object.assign(Error('Assignment forbidden'),{status:400});for(const id of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(id).readOnly=true;$('nativeContactCompany').disabled=true;const body=state.mode==='create'?{...state.command,id:state.id}:{action:'update',...state.command,...(state.requireEmptyPhone?{require_empty_phone:true}:{})};const result=await api('/api/platform/crm/native/contacts'+(state.mode==='edit'?'/'+state.id:''),{method:'POST',body:JSON.stringify(body)},state.scope);if(!formCurrent(state))return;if(!result.data||String(result.data.id).toLowerCase()!==state.id){const error=Error('Save receipt did not match');error.unknown=true;throw error}state.savedContact=result.data;state.syncReceipt=result.data.sync;window.tenantCrmSaveReceipt?.show(['contactsSyncReceipt','nativeContactSyncReceipt'],state.syncReceipt);state.phase='contact_saved';for(const id of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(id).readOnly=true}
if(state.selectedCompany!==state.previousCompany){const selected=state.selectedCompany;if(!contactRelationAllowed(state.actions,'company',!selected))throw Object.assign(Error('Assignment forbidden'),{status:403});const command=companyCommand(state.actions,state.id,selected||state.previousCompany,!selected);await api(command.path,{method:'POST',body:JSON.stringify(command.body)},state.scope);if(!formCurrent(state))return;state.previousCompany=selected}
if(!formCurrent(state))return;await saved(state)}
catch(error){if(!error.stale&&state.scope.epoch===epoch&&state.scope.owner===identity(profile)&&(error.status===403&&state.phase==='unsaved'||error.status===409&&error.code!=='scoped_relation_sync_not_configured'&&/context|identity|scope/.test(String(error.code||'')))){await proveAccess(state);return}if(!formCurrent(state))return;const uncertain=error.unknown||!error.status||error.status>=500;if(state.phase==='unsaved'&&uncertain){state.unknown=true;$('nativeContactModalError').textContent=t('unknown');checkButton(state)}else{$('nativeContactModalError').textContent=t(error.code==='duplicate_contact_phone'?'duplicatePhone':error.code==='scoped_relation_sync_not_configured'?'syncRelationBlocked':state.phase==='contact_saved'?'partial':'saveError');button.textContent=t(state.phase==='contact_saved'?'assign':'save');button.disabled=false;if(state.phase==='unsaved'){state.retryCommand=false;for(const id of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(id).readOnly=false;$('nativeContactCompany').disabled=!state.companyLoaded||!contactRelationAllowed(state.actions,'company')&&(!state.previousCompany||!contactRelationAllowed(state.actions,'company',true))}}$('nativeContactModalError').classList.add('show')}finally{state.exitAfterSave=false;delete button.dataset.saving;}
}
async function saved(state){
 if(!formCurrent(state))return;
 const form=$('nativeContactForm'),button=form.querySelector('[type=submit]'),finish=state.exitAfterSave;
 const wasCreate=state.mode==='create',receipt=state.savedContact;
 if(state.embedded&&state.previousCard===card&&receipt?.display_name){
  card.row={...card.row,...receipt,id:state.id,key:'native:'+state.id,actions:{...state.actions,...receipt.actions},company_id:state.previousCompany,company_name:card.row.company_name};
  card.dialogue?.dispose();card.dialogue=null;
  card.loaded.clear();enableRelatedTabs(card);
  ensureCard().dataset.id=state.id;
  $('nativeEntityTitle').textContent=receipt.display_name;
 }
 form.dataset.dirty='false';message='';
 if(window.tenantCrmSaveFeedback?.saved)window.tenantCrmSaveFeedback.saved();else message=t('saved');
 if(receipt&&state.originCurrent?.())state.onSaved?.(receipt);
 if(finish){
  state.phase='complete';closeForm(true);
  if(state.previousCard&&card===state.previousCard&&cardCurrent(state.previousCard)&&(visible()||state.previousCard.isCurrent))
   void openNative(state.previousCard.row.id,{push:false,isCurrent:state.previousCard.isCurrent});
 }else{
  state.mode='edit';state.phase='unsaved';state.command=null;state.unknown=false;state.retryCommand=false;state.requireEmptyPhone=false;
  state.selectedCompany=state.previousCompany;
  if(wasCreate)state.onSaved=null;
  const writable=receipt?.actions?.update??state.actions?.update??false;
  state.actions={...state.actions,...receipt?.actions};
  if(wasCreate&&state.embedded){$('contactCompanyPicker')?.remove();setupCompanyPicker(state,card.row);}
  for(const id of ['nativeContactName','nativeContactPhone','nativeContactEmail'])$(id).readOnly=!writable;
  $('nativeContactCompany').disabled=!writable||!state.companyLoaded||(!contactRelationAllowed(state.actions,'company')&&(!state.previousCompany||!contactRelationAllowed(state.actions,'company',true)));
  $('nativeContactModalError').textContent='';$('nativeContactModalError').classList.remove('show');
  button.disabled=!writable;button.hidden=!writable;
  configureContactEditorDeletion(state);translate();
 }
 const index=page?.data?.findIndex(row=>row.id===state.id)??-1;
 if(index>=0&&receipt){page.data[index]={...page.data[index],...receipt,company_id:state.previousCompany||null};render();}
 else if(wasCreate&&receipt&&page&&source!=='kommo'&&!query&&!offset){
  page.data.unshift({key:'native:'+state.id,kind:'native_contact',source:'native',...receipt,actions:state.actions});
  page.total++;page.source_total++;
  if(page.data.length>limit)page.data.pop();
  page.next_offset=page.total>limit?limit:null;render();
 }

}
async function archiveCurrent(){const token=card;if(!token||!cardCurrent(token)||token.row.actions?.archive!==true||!confirm(t('archiveConfirm')))return;try{await api('/api/platform/crm/native/contacts/'+token.row.id,{method:'POST',body:JSON.stringify({action:'archive'})},token.scope);if(!cardCurrent(token))return;message=t('archived');resetEmbeddedEditor();closeCard();if(current(token.scope))void refresh(undefined,true)}catch(error){if(cardCurrent(token))$('nativeEntityBody').insertAdjacentHTML('beforeend','<p role="alert">'+esc(t('saveError'))+'</p>')}}
async function route(force=false){
 if(navigating||!visible()||!active()||!checkBinding())return;
 if(formState)$('nativeContactModal').style.display='';
 const revision=++routeRevision,requested=routeState(),s=scope();source=requested.source;query=requested.query;offset=requested.offset;
 const loaded=await refresh(undefined,force);if(!loaded||!current(s)||!visible()||revision!==routeRevision)return;
 if(formState&&formCurrent(formState)&&(!formState.embedded||formState.mode==='create'))return;
 if(formState?.embedded&&formState.newCard&&formCurrent(formState))return;
 const target=requested.native?'native:'+String(requested.native).toLowerCase():requested.entry||(requested.legacy?'legacy-deal:'+requested.legacy:'');
 if(ownedCard()&&$('nativeEntityCard').classList.contains('show')&&(requested.native&&card.row.key===target||requested.entry&&card.row.key===requested.entry||requested.legacy&&card.row.lead_id===requested.legacy))return;
 if(requested.native){if(uuid(requested.native))await openNative(requested.native,{push:false});else{readState='error';readError=t('cardError');render()}}
 else if(requested.entry||requested.legacy){try{const data=await api(listingPath({source:'kommo',search:'',offset:'0',...(requested.entry?{row_key:requested.entry}:{legacy_deal_id:requested.legacy})}),{},s);if(!current(s)||!visible()||revision!==routeRevision)return;const row=data.data?.[0];if(!row)throw Error('No contact target');await openEntry(row,{push:false,legacyDealId:requested.legacy||null})}catch(error){if(current(s)&&revision===routeRevision){readState='error';readError=t('cardError');render()}}}
 else if(ownedCard()){resetEmbeddedEditor();const modal=$('nativeEntityCard');cardRevision++;card=null;modal.classList.remove('show');$('nativeEntityBody').replaceChildren();delete modal.dataset.contactsDirectoryOwner;const scroll=history.state?.contacts?.scroll;if(typeof scroll==='number')requestAnimationFrame(()=>{if(current(s)&&visible()&&revision===routeRevision)window.scrollTo({top:scroll})})}
}
function curtain(on){
 const form=$('nativeContactModal');form.style.display=on?'none':'';form.toggleAttribute('inert',on);
 if(ownedCard()){const modal=$('nativeEntityCard');modal.style.display=on?'none':'';modal.toggleAttribute('inert',on)}
}
async function proofRead(path,data){
 const s={tenant:String(data.member.tenant_id),user:String(data.member.telegram_id)};
 const response=await fetch(scopedURL(path,s),{credentials:'same-origin',cache:'no-store',signal:new AbortController().signal});
 const result=await response.json();if(!response.ok||result?.success!==true)throw Object.assign(Error('Contact proof failed'),{status:response.status});return result;
}
async function proveAccess(rejected){
 if(accessProof?.promise&&!accessProof.failed)return accessProof.promise;
 const original=accessProof,token={owner:identity(profile),epoch,rejected:original?.rejected||rejected,form:formState,card:ownedCard()?card:null,focus:original?.focus||document.activeElement,controls:[...$('nativeContactForm').querySelectorAll('input,select,button')].map(node=>({node,disabled:node.disabled,readOnly:node.readOnly})),failed:false,promise:null};
 accessProof=token;curtain(true);render();
 token.promise=(async()=>{try{
  window.tenantRequestCoordinator?.reset();
  const data=window.tenantReloadProfile?await window.tenantReloadProfile():await fetch('/api/platform/me',{credentials:'same-origin',cache:'no-store',signal:new AbortController().signal}).then(async response=>{const result=await response.json();if(!response.ok||!result?.success)throw Object.assign(Error('Authentication required'),{status:response.status});setProfile(result);return result});
  if(accessProof!==token||epoch!==token.epoch)return false;
  if(identity(data)!==token.owner||data.member?.active!==true){clearOwned();profile=data;profileKey=fingerprint(data);paused=false;render();return false}
  const verifiedKey=fingerprint(data),metadata=await proofRead('/api/platform/crm/native/contacts?listing=1&source=native&limit=1',data);
  if(accessProof!==token||epoch!==token.epoch)return false;if(fingerprint(profile)!==verifiedKey)throw Error('Contact proof context changed');
  if(metadata.actions?.view!==true)throw Object.assign(Error('Contact view denied'),{status:403});
  const freshForm=token.form?.mode==='edit'?await proofRead('/api/platform/crm/native/contacts/'+token.form.id,data):null;
  if(accessProof!==token||epoch!==token.epoch)return false;if(fingerprint(profile)!==verifiedKey)throw Error('Contact proof context changed');
  const oldCard=token.card;

  if(oldCard&&ownedCard()&&card===oldCard&&token.form?.mode==='create'&&token.form.previousCard===oldCard){
   token.cardResult=metadata.actions?.create===true?oldCard.row:null;
  }
  else if(oldCard&&ownedCard()&&card===oldCard){
   try{const result=oldCard.row.kind==='native_contact'?await proofRead('/api/platform/crm/native/contacts/'+oldCard.row.id,data):await proofRead('/api/platform/crm/native/contacts?'+new URLSearchParams({listing:'1',source:'kommo',...(oldCard.legacyDealId?{legacy_deal_id:oldCard.legacyDealId}:{row_key:oldCard.row.key})}),data);
    if(accessProof!==token||epoch!==token.epoch)return false;if(fingerprint(profile)!==verifiedKey)throw Error('Contact proof context changed');
    token.cardResult=oldCard.row.kind==='native_contact'?{...result.data,key:oldCard.row.key,kind:'native_contact',source:'native',actions:metadata.actions}:result.data?.[0];
   }catch(error){if(error.status!==403&&error.status!==404)throw error;token.cardResult=null}
  }
  if(accessProof!==token||epoch!==token.epoch)return false;if(fingerprint(profile)!==verifiedKey)throw Error('Contact proof context changed');
  epoch++;listRevision++;routeRevision++;flight=null;page=null;loadedKey='';readState='error';readError=t('error');
  if(oldCard&&card===oldCard&&ownedCard()){
   if(token.cardResult&&token.form?.embedded){
    oldCard.row=token.cardResult;oldCard.scope=scope();oldCard.revision=++cardRevision;
    $('nativeEntityCard').dataset.contactsDirectoryOwner=String(oldCard.revision);
    oldCard.dialogue?.dispose();oldCard.dialogue=null;oldCard.loaded?.clear();
    oldCard.historyContext=window.tenantCrmSyncHistory?.capture();
    $('nativeEntityBody').querySelector('[data-contact-sync-panel]')?.remove();
    renderContactMenu(oldCard);
   renderContactCreation(oldCard);
    $('nativeEntityBody').querySelectorAll('[data-contact-panel]:not([data-contact-panel=general])').forEach(panel=>panel.replaceChildren());
    oldCard.tab='general';
    $('nativeEntityBody').querySelectorAll('[data-contact-panel]').forEach(panel=>panel.hidden=panel.dataset.contactPanel!=='general');
    $('nativeEntityBody').querySelectorAll('[data-contact-tab]').forEach(button=>button.classList.toggle('active',button.dataset.contactTab==='general'));
    $('nativeEntityBody').querySelectorAll('[data-contact-tab]:not([data-contact-tab=general])').forEach(button=>button.disabled=true);
   }
   else if(token.cardResult){const next={...oldCard,row:token.cardResult,scope:scope(),revision:++cardRevision};card=next;$('nativeEntityCard').dataset.contactsDirectoryOwner=String(next.revision);$('nativeEntityBody').innerHTML=primaryCard(next.row)+'<p role="status">'+esc(t('limited'))+'</p>';$('nativeEntityCard').querySelector('[data-native-card-edit]').hidden=true;$('nativeEntityCard').querySelector('[data-native-card-archive]').hidden=next.row.actions?.archive!==true;}
   else{$('nativeEntityCard').classList.remove('show');$('nativeEntityBody').replaceChildren();delete $('nativeEntityCard').dataset.contactsDirectoryOwner;card=null;cardRevision++;resetEmbeddedEditor()}
  }
  if(token.form&&formState===token.form){
   const old=token.form,next={...old,scope:scope(),revision:++formRevision,actions:{...metadata.actions,...freshForm?.data?.actions},previousCard:old.previousCard===oldCard?card:old.previousCard};formState=next;
   const blocked=old===token.rejected||next.actions[old.mode==='edit'?'update':'create']!==true;
   if(blocked){next.blocked=true;for(const item of token.controls){if(item.node.matches('input:not([type=hidden])')){item.node.disabled=false;item.node.readOnly=true}else item.node.disabled=true}$('nativeContactModal').querySelectorAll('[data-crm-close]').forEach(button=>button.disabled=false);$('nativeContactModalError').textContent=t('limited');$('nativeContactModalError').classList.add('show')}
   else{for(const item of token.controls){item.node.disabled=item.disabled;if(item.readOnly!==undefined)item.node.readOnly=item.readOnly}if(next.unknown)checkButton(next)}
  }
  accessProof=null;curtain(false);render();if(token.focus?.isConnected&&visible())token.focus.focus({preventScroll:true});void refresh(undefined,true);return true;
 }catch(error){
  if(accessProof!==token||epoch!==token.epoch)return false;
  if(error.status===401||error.status===403||error.status===404||error.status===409){clearOwned();readState='error';readError=t('denied');render()}
  else{token.failed=true;curtain(true);render()}
  return false;
 }finally{token.promise=null}})();return token.promise;
}
function setProfile(data){
 const next=fingerprint(data),changed=profileKey&&next!==profileKey,identityChanged=identity(data)!==identity(profile),selectedLegacy=ownedCard()?card.legacyDealId:null;
 if(accessProof&&identity(data)===accessProof.owner){profile=data;profileKey=next;paused=false;render();return}
 if(changed)clearOwned();profile=data;profileKey=next;paused=false;if(identityChanged&&changed)clearContactSelection(selectedLegacy);render();if(visible())void route();
}
const style=document.createElement('style');style.textContent='#nativeEntityCard:not([data-type=contact]) [data-contact-actions]{display:none}#nativeEntityCard[data-type=contact] [data-contact-actions]{display:flex;align-items:center;gap:8px}#nativeEntityCard[data-type=contact]:has([data-contact-actions]) .modal-head>:is(.close,.crm-header-actions:not([data-contact-actions])),#nativeEntityCard[data-type=contact]:has([data-contact-actions]) .modal-card>.crm-modal-actions{display:none}#nativeEntityCard[data-type=contact]:has(#nativeContactForm button[type=submit][hidden]) [data-contact-save]{display:none}#nativeEntityCard[data-type=contact]:has(#nativeContactForm button[type=submit]:disabled) [data-contact-save]{opacity:.55}#view-customers .toolbar:has(#customerSearch){display:flex;align-items:center;flex-wrap:nowrap}#contactsSourceControl{display:flex;align-items:center;gap:6px}#contactsSourceControl[hidden]{display:none}#customerSearch{width:min(48%,300px);min-width:0}#contactsSource,#customerSearch{min-height:40px;height:40px;box-sizing:border-box;margin:0}#view-customers .contacts-directory-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:14px;min-width:0}#view-customers .contacts-directory-row>div{min-width:0}#view-customers .contacts-directory-row b,#view-customers .contacts-directory-row .sub{overflow-wrap:anywhere;white-space:normal}#view-customers #contactsSourceControl:not([hidden]){display:flex;align-items:center;gap:6px;width:auto;max-width:50%}#contactsSourceControl>span{flex:none}#contactsSource{max-width:100%;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--card);color:var(--ink)}#contactsPagination{padding-top:14px}#view-customers button,#nativeContactModal button,#nativeEntityCard[data-contacts-directory-owner] button{min-height:44px}#nativeEntityCard[data-contacts-directory-owner] .modal-card{max-height:calc(100dvh - 24px);overflow:auto}#nativeEntityCard[data-contacts-directory-owner] .meta{overflow-wrap:anywhere}#nativeEntityCard[data-contacts-directory-owner] .modal-card{box-sizing:border-box;width:min(760px,calc(100vw - 24px));max-width:calc(100vw - 24px);min-width:0}#nativeEntityCard[data-contacts-directory-owner] .crm-relation-tabs{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}#nativeEntityCard[data-contacts-directory-owner] .crm-relation-tabs button{padding:8px 12px;max-width:100%;white-space:normal}#nativeEntityCard[data-contacts-directory-owner] .crm-modal-actions{display:flex;flex-wrap:wrap;gap:8px;justify-content:flex-end}#nativeEntityCard[data-contacts-directory-owner] .crm-modal-actions button{max-width:100%;white-space:normal;flex:0 1 auto}@media(max-width:600px){#view-customers .contacts-directory-row{align-items:stretch;flex-direction:column}#contactsSourceControl{width:100%;min-width:0}#contactsSource{width:100%}#view-customers .contacts-directory-row .crm-toolbar-actions{display:flex;gap:8px;flex-wrap:wrap}}';document.head.append(style);
const accessRetry=document.createElement('button');accessRetry.id='contactsAccessRetry';accessRetry.className='outline';accessRetry.type='button';accessRetry.hidden=true;$('contactsStatus').after(accessRetry);accessRetry.onclick=()=>void proveAccess(accessProof?.rejected);
$('customerSearch').oninput=()=>{routeRevision++;query=$('customerSearch').value;offset=0;clearTimeout(debounce);listRevision++;readState='loading';render();listURL();debounce=setTimeout(()=>void refresh(undefined,true),180)};
let sourcePreferenceQueue=Promise.resolve();
$('contactsSource').onchange=()=>{
 if(!active())return;
 routeRevision++;source=$('contactsSource').value;offset=0;listRevision++;page=null;loadedKey='';listURL(true);
 const captured=scope(),selection=source;
 sourcePreferenceQueue=sourcePreferenceQueue.catch(()=>{}).then(async()=>{
   if(!current(captured))return;
   try{await api('/api/platform/crm/native/contacts',{method:'POST',
     body:JSON.stringify({action:'set_source_preference',source:selection})},captured);}
   catch(error){if(current(captured)&&source===selection&&!error.stale){
     $('customersNotice').textContent=({ru:'Не удалось сохранить источник',az:'Mənbə yadda saxlanmadı',en:'Could not save the source'}[window.tenantI18n?.language]||'Could not save the source');
   }}
 });
 void refresh(undefined,true);
};
$('customersRefresh').onclick=()=>void refresh(undefined,true);$('contactsPrevious').onclick=()=>{routeRevision++;offset=Math.max(0,offset-limit);listURL(true);void refresh(undefined,true)};$('contactsNext').onclick=()=>{if(page?.next_offset==null)return;routeRevision++;offset=page.next_offset;listURL(true);void refresh(undefined,true)};
$('nativeContactCreate').onclick=()=>void openForm('create');$('nativeContactForm').onsubmit=saveForm;$('nativeContactModal').querySelectorAll('[data-crm-close]').forEach(button=>button.onclick=()=>closeForm());$('nativeContactModal').onclick=event=>{if(event.target===$('nativeContactModal'))closeForm()};
document.addEventListener('keydown',event=>{const modal=formState&&$('nativeContactModal').classList.contains('show')?$('nativeContactModal'):ownedCard()&&$('nativeEntityCard').classList.contains('show')?$('nativeEntityCard'):null;if(!modal||!active()||window.tenantUnsavedClose?.active())return;if(event.key==='Escape'){event.preventDefault();if(modal.id==='nativeContactModal')closeForm();else closeCard()}else if(event.key==='Tab'){const controls=[...modal.querySelectorAll('button,input,select,a[href]')].filter(node=>!node.disabled&&!node.hidden&&!node.closest('[hidden]')&&node.type!=='hidden');const first=controls[0],last=controls.at(-1);if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}}});
document.addEventListener('tenant-profile',event=>setProfile(event.detail));document.addEventListener('tenant-auth-pending',()=>{paused=true;clearOwned()});document.addEventListener('tenant-auth-invalid',()=>{paused=true;clearOwned();profile=null;profileKey='';render()});document.addEventListener('tenant-language',()=>{
 render();if(!ownedCard()||!cardCurrent(card))return;
 const labels=contactCreateCopy(),body=$('nativeEntityBody');
 const task=body.querySelector('[data-contact-create-task]'),appeal=body.querySelector('[data-contact-create-appeal]');
 if(task)task.textContent=labels.task;
 if(appeal)appeal.textContent=labels.appeal;
});document.addEventListener('tenant-crm-reauthorized',()=>{if(visible()&&active())void refresh(undefined,true)});
document.addEventListener('tenant-company-priority-changed',()=>{
 loadedAt=0;
 if(visible()&&active())void refresh(undefined,true);
});
document.addEventListener('tenant-crm-refresh-failed',()=>{if(visible()&&active()&&page){readState='error';readError=t('stale');render()}});
document.addEventListener('tenant-view',()=>{if(visible())void route();else{routeRevision++;listRevision++;flight=null;if(formState?.embedded)resetEmbeddedEditor();if(formState&&!(formState.dealOrigin&&formCurrent(formState)))$('nativeContactModal').style.display='none';if(ownedCard()){$('nativeEntityCard').classList.remove('show')}}});window.addEventListener('popstate',()=>void route());
function closeInline(isCurrent){
 if(isCurrent&&formState?.originCurrent===isCurrent)closeForm(true);
 if(!isCurrent||card?.isCurrent!==isCurrent)return;
 if(formState?.previousCard===card)closeForm(true);
 closeCard();
}
function offerPhone({id,phone,name,isCurrent}){
 if(!isCurrent?.()||!/^\+[1-9][0-9]{6,14}$/.test(phone)||formState)return false;
 return openForm(id?'edit':'create',id,{phone,name,isCurrent});
}
async function createFromTask(initial){
 if(!initial?.isCurrent?.())return false;
 if(formState){
  const modal=$('nativeContactModal'),form=$('nativeContactForm'),submit=form.querySelector('[type=submit]');
  // The enclosing CRM can hide this overlay on navigation without releasing its controller.
  const hidden=!modal.classList.contains('show')||modal.style.display==='none';
  if(formState.embedded||!hidden||form.dataset.dirty==='true'||submit.dataset.saving||formState.unknown||formState.command)return false;
  closeForm(true);
 }
 const ok=await openForm('create',null,initial);
 if(!ok&&formState?.originCurrent===initial.isCurrent)closeForm(true);
 return ok;
}
const createPickerOwners=new WeakMap();
let createPickerRights;
function mountCreatePicker(input,{isCurrent,onSaved,beforeOpen,onUnavailable}){
 if(!input?.parentNode||typeof isCurrent!=='function')return;
 let wrap=input.parentElement;
 if(!wrap.classList.contains('crm-contact-picker-input')){
  wrap=document.createElement('span');wrap.className='crm-contact-picker-input';
  input.before(wrap);wrap.append(input);
 }
 let button=wrap.querySelector('[data-crm-contact-create]');
 if(!button){
  button=document.createElement('button');button.type='button';button.dataset.crmContactCreate='';
  button.textContent='+';wrap.append(button);
 }
 button.setAttribute('aria-label',t('create'));button.title=t('create');button.hidden=true;
 const token=Symbol(),s=scope();let opening=false;createPickerOwners.set(input,token);
 const mounted=()=>createPickerOwners.get(input)===token&&current(s)&&isCurrent();
 const available=()=>mounted()&&input.isConnected&&!input.disabled&&!input.readOnly&&!input.hidden;
 const insideDeal=!!input.closest('#dealModal,#nativeDealModal,#nativeEntityCard[data-type=deal]');
 // Keep the search focused until click runs, so blur cannot tear down the plus.
 button.onmousedown=event=>{if(insideDeal&&event.button===0&&available())event.preventDefault();};
 button.onclick=async event=>{
  event.preventDefault();event.stopPropagation();
  if(opening||button.hidden||!available())return;
  opening=true;button.setAttribute('aria-busy','true');
  const value=input.tagName==='INPUT'?input.value.trim():'';
  const number=value.replace(/[^0-9+]/g,'');
  const initial=/^[+0-9() .-]+$/.test(value)&&/^[+]?[0-9]{7,15}$/.test(number)
    ?{phone:number}:value&&!/[0-9]/.test(value)?{phone:'',name:value}:{};
  try{
   beforeOpen?.();
   if(!await createFromTask({...initial,dealOrigin:insideDeal,returnToOrigin:true,isCurrent:mounted,onSaved})&&available())onUnavailable?.(t('cardError'));
  }
  finally{opening=false;if(mounted())button.removeAttribute('aria-busy');}
 };
 if(!active())return;
 const now=Date.now();
 if(!createPickerRights||createPickerRights.epoch!==s.epoch||createPickerRights.owner!==s.owner||createPickerRights.until<now){
  createPickerRights={...s,until:now+15000,request:nativeRights(s).then(rights=>rights.create===true).catch(()=>false)};
 }
 void createPickerRights.request.then(allowed=>{if(mounted()&&input.isConnected)button.hidden=!allowed;});
}
const createPickerStyle=document.createElement('style');
createPickerStyle.textContent='.crm-contact-picker-input{position:relative;display:block;min-width:0;flex:1;width:100%}.crm-contact-picker-input:has(>[hidden]:first-child){display:none}.crm-contact-picker-input:has(>[data-crm-contact-create]:not([hidden]))>input,.crm-contact-picker-input:has(>[data-crm-contact-create]:not([hidden]))>select{box-sizing:border-box;padding-inline-end:48px;width:100%}.crm-contact-picker-input>[data-crm-contact-create]:not([hidden]){position:absolute;inset-inline-end:2px;top:50%;transform:translateY(-50%);display:grid;place-items:center;padding:0;width:44px;min-width:44px;height:44px;border:0;background:transparent;box-shadow:none;color:var(--muted);font:500 22px/1 system-ui;z-index:1}.crm-contact-picker-input>[data-crm-contact-create]{isolation:isolate}.crm-contact-picker-input>[data-crm-contact-create]:hover{background:transparent;color:var(--ink)}.crm-contact-picker-input>[data-crm-contact-create]::before{content:"";position:absolute;inset:6px;z-index:-1;border-radius:7px;pointer-events:none}.crm-contact-picker-input>[data-crm-contact-create]:hover::before{background:color-mix(in srgb,var(--app-accent,#007fbd) 9%,transparent)}.crm-contact-picker-input:has(>input:disabled)>[data-crm-contact-create],.crm-contact-picker-input:has(>input[readonly])>[data-crm-contact-create],.crm-contact-picker-input:has(>select:disabled)>[data-crm-contact-create]{display:none}';
createPickerStyle.textContent+='.crm-contact-picker-input:has(>[data-crm-contact-clear]:not([hidden]))>input{padding-inline-end:48px}.crm-contact-picker-input:has(>[data-crm-contact-clear]:not([hidden])):has(>[data-crm-contact-create]:not([hidden]))>input{padding-inline-end:84px}.crm-contact-picker-input>[data-crm-contact-clear]:not([hidden]){position:absolute;inset-inline-end:3px;top:50%;transform:translateY(-50%);display:grid;place-items:center;padding:0;width:38px;min-width:38px;height:36px;border:0;background:transparent;box-shadow:none;color:var(--muted);font:500 20px/1 system-ui;z-index:2}.crm-contact-picker-input:has(>[data-crm-contact-create]:not([hidden]))>[data-crm-contact-clear]{inset-inline-end:45px}.crm-contact-picker-input>[data-crm-contact-clear]:hover{color:var(--ink);background:transparent}';
document.head.append(createPickerStyle);
function openLegacyContext(id,{isCurrent}={}){
 if(!/^[1-9][0-9]{0,18}$/.test(String(id)))return false;
 return openEntry({key:'legacy-deal:'+id,kind:'legacy_deal_context'},{push:false,legacyDealId:String(id),isCurrent});
}
window.tenantContactsDirectory={refresh,offerPhone,createFromTask,mountCreatePicker,closeEditor:force=>formState?closeForm(force):undefined,openNative,openEntry,openLegacyContext,closeCard,closeInline,create:()=>openForm('create'),edit:id=>openForm('edit',id),editFromDeal:(id,opts)=>{if(!opts.isCurrent()||formState)return false;return openNative(id,{push:false,isCurrent:opts.isCurrent,onEdited:opts.onSaved});},editCurrent:()=>{if(card?.row?.kind==='native_contact'&&card.row.actions?.update===true)return openForm('edit',card.row.id)},archiveCurrent,leaveCard:()=>{resetEmbeddedEditor();if(ownedCard()){$('nativeEntityCard').style.display='';$('nativeEntityCard').removeAttribute('inert')}routeRevision++;cardRevision++;card=null}};
if(window.tenantProfileSnapshot?.member)setProfile(window.tenantProfileSnapshot);else{render();fetch('/api/platform/me',{credentials:'same-origin'}).then(response=>response.ok?response.json():null).then(data=>{if(!profile&&data?.member)setProfile(data)}).catch(()=>{})}
})();
