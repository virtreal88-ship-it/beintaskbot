import React, {useEffect, useRef, useState} from 'react';
import {Box, Button, Flex, Input, Stack, Text} from '@chakra-ui/react';

export function WhatsAppIntegration({profile, onStatus}) {
  const [channels,setChannels]=useState([]),[form,setForm]=useState(false);
  const [phone,setPhone]=useState(''),[name,setName]=useState('');
  const [nameEdit,setNameEdit]=useState(null);
  const [pair,setPair]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [invalid,setInvalid]=useState(false);
  const [confirm,setConfirm]=useState(null);
  const alive=useRef(false),generation=useRef(0),controllers=useRef(new Set());
  const inventoryRevision=useRef(0);
  const owner=profile?.member?.role==='owner';
  const tenant=profile?.tenant?.id || profile?.member?.tenant_id;
  const actor=profile?.member?.telegram_id;
  const request=async(data,source)=>{
    if(!alive.current)throw new Error('Откройте интеграцию заново.');
    const controller=new AbortController();controllers.current.add(controller);
    try {
      const query=new URLSearchParams({expected_tenant_id:tenant,expected_user_id:actor});
      if(source)query.set('source',source);
      const response=await fetch('/api/platform/integrations/whatsapp?'+query,{
        method:data?'POST':'GET',credentials:'same-origin',cache:'no-store',signal:controller.signal,
        headers:{'Content-Type':'application/json'},...(data?{body:JSON.stringify(data)}:{})});
      if(response.status===401 || response.status===403){
        alive.current=false;generation.current++;setPair(null);setChannels([]);setNameEdit(null);setInvalid(true);
        for(const pending of controllers.current)if(pending!==controller)pending.abort();
      }
      const value=await response.json();
      if(!response.ok || !value.success)throw new Error(value.error || 'Не удалось проверить подключение.');
      return value.result;
    } finally {controllers.current.delete(controller);}
  };
  const load=async()=>{
    const revision=++inventoryRevision.current;
    const value=await request();
    if(!alive.current||revision!==inventoryRevision.current)return;
    setChannels(value.channels);onStatus?.(value.channels.some(c=>c.messages_ready));
  };
  useEffect(()=>{
    alive.current=true;setInvalid(false);setNameEdit(null);
    const invalidate=()=>{alive.current=false;generation.current++;setPair(null);setForm(false);setPhone('');setName('');setNameEdit(null);setConfirm(null);setBusy(false);setChannels([]);setInvalid(true);for(const c of controllers.current)c.abort();};
    const profileChanged=()=>{const fresh=window.tenantProfileSnapshot?.member;if(fresh && (String(fresh.tenant_id)!==String(tenant)||String(fresh.telegram_id)!==String(actor)||fresh.role!=='owner'))invalidate();};
    document.addEventListener('tenant-auth-invalid',invalidate);document.addEventListener('tenant-auth-pending',invalidate);document.addEventListener('tenant-profile',profileChanged);
    if(owner)load().catch(e=>{if(alive.current)setError(e.message);});
    return()=>{alive.current=false;generation.current++;for(const c of controllers.current)c.abort();controllers.current.clear();document.removeEventListener('tenant-auth-invalid',invalidate);document.removeEventListener('tenant-auth-pending',invalidate);document.removeEventListener('tenant-profile',profileChanged);};
  },[tenant,actor,owner]);
  useEffect(()=>{
    if(!pair?.channel_id || !form)return;
    let stopped=false,timer;
    const current=++generation.current;
    const poll=async()=>{
      try {
        let value=await request(null,pair.channel_id);
        if(stopped || !alive.current || current!==generation.current)return;
        if(value.state==='ready' && value.activation_pending){
          value=await request({action:'activate',source:pair.channel_id});
          if(stopped || !alive.current || current!==generation.current)return;
        }
        setPair(value);setError('');
        if(value.state==='ready' && !value.activation_pending){await load();return;}
      } catch(e){if(!stopped && alive.current)setError(e.message);}
      if(!stopped)timer=setTimeout(poll,5000);
    };
    timer=setTimeout(poll,1000);
    return()=>{stopped=true;clearTimeout(timer);};
  },[pair?.channel_id,form]);
  const run=async(action)=>{
    if(busy)return;setBusy(true);setError('');
    try{await action();}catch(e){if(alive.current)setError(e.message);}
    finally{if(alive.current)setBusy(false);}
  };
  const submitName=(event,channel,value)=>{
    event.preventDefault();
    const name=value.trim();
    if(!name||name===channel.name)return;
    void run(async()=>{
      const updated=await request({action:'rename',source:channel.id,name});
      if(!alive.current)return;
      inventoryRevision.current++;
      setChannels(previous=>previous.map(item=>item.id===updated.id?{...item,name:updated.name}:item));
      setNameEdit(null);
    });
  };
  const disconnectable=channels.filter(c=>c.state!=='preparing');
  if(invalid)return <Text role="alert">Доступ изменился. Откройте интеграцию заново.</Text>;
  if(!owner)return <Text>Подключением номеров управляет владелец компании. Доступ сотрудников к диалогам и звонкам задаётся в правах источника.</Text>;
  return <Stack gap="4" data-whatsapp-integration="true">
    <Text color="app.muted">Один QR для переписки и звонков. Connect остаётся отдельной резервной интеграцией.</Text>
    {error && <Box role="alert" p="3" borderWidth="1px" borderRadius="lg">{error}</Box>}
    {confirm && <Box role="alertdialog" aria-label={confirm.remove?'Подтверждение удаления':'Подтверждение отключения'} p="4" borderWidth="1px" borderRadius="xl">
      <Text fontWeight="700">{confirm.remove?'Удалить номер '+confirm.name+' из списка?':confirm.all?'Отключить все номера Ватсапп?':'Отключить номер '+confirm.name+'?'}</Text>
      <Text mt="2">{confirm.remove?'История переписки, записи звонков и права сохранятся. Номер можно добавить снова.':'Переписка и звонки в Beintaskbot остановятся. История, записи и права сохранятся. Подключение можно включить снова здесь.'}</Text>
      <Flex gap="2" mt="3"><Button colorPalette={confirm.remove?'red':undefined} disabled={busy} onClick={()=>run(async()=>{
        const data=confirm.remove?{action:'remove',source:confirm.source}:{action:confirm.all?'disconnect_all':'disconnect',sources:confirm.sources};
        try{await request(data);}catch(e){await load().catch(()=>{});throw e;}
        if(alive.current)setConfirm(null);
        await load();
      })}>{confirm.remove?'Удалить':'Отключить'}</Button>
        <Button variant="outline" disabled={busy} onClick={()=>setConfirm(null)}>Отмена</Button></Flex>
    </Box>}
    {!form ? <>
      <Flex gap="2" wrap="wrap">
        <Button disabled={busy} onClick={()=>{setPair(null);setPhone('');setName('');setNameEdit(null);setForm(true);setError('');}}>Подключить номер</Button>
        <Button variant="outline" disabled={busy} onClick={()=>run(load)}>Обновить</Button>
        {disconnectable.length>0 && <Button variant="outline" disabled={busy} onClick={()=>setConfirm({all:true,sources:disconnectable.map(c=>c.id)})}>Отключить интеграцию</Button>}
      </Flex>
      {channels.length===0 && <Text color="app.muted">Подключённых номеров пока нет.</Text>}
      {channels.map(c=><Box key={c.id} p="4" borderWidth="1px" borderRadius="xl" data-whatsapp-source={c.id}>
        <Flex justify="space-between" gap="3" wrap="wrap"><Box><Text fontWeight="700">{c.name}</Text><Text color="app.muted">+{c.phone}</Text></Box>
          <Flex gap="2" wrap="wrap">
          {nameEdit?.source!==c.id && <Button size="sm" variant="outline" disabled={busy} onClick={()=>{
            setError('');setNameEdit({source:c.id,value:c.name||''});
          }}>Изменить имя</Button>}
          {c.state!=='stopping' && !c.duplicate_pending && <Button size="sm" variant="outline" disabled={busy} onClick={()=>run(async()=>{
            const action=c.paused?'resume':c.activation_pending?'continue':null;
            const value=action?await request({action,source:c.id}):await request(null,c.id);
            if(alive.current){setPair(value);setNameEdit(null);setForm(true);}
          })}>{c.paused?'Подключить снова':c.activation_pending?'Продолжить подключение':'Подключение'}</Button>}
          {c.state!=='stopped' && c.state!=='preparing' && (!c.duplicate_pending || c.state==='stopping') && <Button size="sm" variant="outline" disabled={busy} onClick={()=>setConfirm({sources:[c.id],name:'+'+c.phone})}>{c.state==='stopping'?'Повторить отключение':'Отключить номер'}</Button>}
          {c.can_remove && <Button size="sm" variant="outline" colorPalette="red" disabled={busy} onClick={()=>setConfirm({remove:true,source:c.id,name:'+'+c.phone})}>Удалить</Button>}
          </Flex>
        </Flex>
        {nameEdit?.source===c.id && <Box as="form" mt="3" onSubmit={event=>submitName(event,c,nameEdit.value)}>
          <label>Имя канала<Input required maxLength={100} autoFocus value={nameEdit.value} disabled={busy}
            onChange={event=>setNameEdit({source:c.id,value:event.target.value})}/></label>
          <Flex gap="2" mt="2" wrap="wrap">
            <Button size="sm" type="submit" disabled={busy||!nameEdit.value.trim()||nameEdit.value.trim()===c.name}>Сохранить</Button>
            <Button size="sm" type="button" variant="outline" disabled={busy} onClick={()=>{setNameEdit(null);setError('');}}>Отмена</Button>
          </Flex>
        </Box>}
        {c.duplicate_pending && <Text mt="2" fontSize="sm" color="app.muted">Повторная запись. У номера уже есть другой источник.</Text>}
        {c.paused?<Text mt="2" fontSize="sm">{c.state==='stopped'?'Номер отключён. История сохранена.':'Новые операции остановлены. Подтверждение отключения ещё не получено; повторите отключение.'}</Text>:<Flex gap="4" mt="2" wrap="wrap"><Text fontSize="sm">Переписка: {c.messages_ready?'подключена':c.activation_pending?'ожидает подключения':'недоступна'}</Text><Text fontSize="sm">Звонки: {c.calls_ready?'подключены':'недоступны'}</Text></Flex>}
      </Box>)}
    </> : <Box p="4" borderWidth="1px" borderRadius="xl">
      <Stack gap="3">
        <Text fontWeight="700">Подключение номера</Text>
        {!pair && <>
          <Text fontSize="sm">Для повторного подключения укажите тот же номер. Существующий источник, история и права сохранятся. Если номер работает через Connect, сначала отключите его там.</Text>
          <label>Номер WhatsApp<Input aria-label="Номер WhatsApp" type="tel" autoComplete="tel" placeholder="+994…" value={phone} onChange={e=>setPhone(e.target.value)} disabled={busy}/></label>
          <label>Название источника<Input aria-label="Название источника" maxLength={100} value={name} onChange={e=>setName(e.target.value)} disabled={busy}/></label>
          <Button disabled={busy || !/^\+?[1-9][0-9]{5,21}$/.test(phone)} onClick={()=>run(async()=>{const value=await request({action:'begin',phone,name});if(alive.current)setPair(value);})}>{busy?'Подготовка…':'Сгенерировать QR'}</Button>
        </>}
        {pair && <>
          <Text>+{pair.phone}</Text>
          {pair.state==='ready' && !pair.activation_pending ? <Text role="status">Переписка и звонки подключены.</Text> : pair.qr ? <>
            <Text>WhatsApp → Связанные устройства → Привязка устройства. Сканируйте только номером +{pair.phone}.</Text>
            <img alt="QR подключения WhatsApp" src={'data:image/png;base64,'+pair.qr} style={{width:280,maxWidth:'100%',alignSelf:'center'}}/>
          </> : <Text role="status">{pair.state==='identity_mismatch'?'Отсканирован другой номер. Подключение не активировано.':pair.state==='ready'?'Подтверждаем подключение…':'Ожидаем подключение WhatsApp. Проверка обновляется автоматически.'}</Text>}
        </>}
        <Button variant="outline" disabled={busy} onClick={()=>{generation.current++;setForm(false);setPair(null);run(load);}}>К списку номеров</Button>
      </Stack>
    </Box>}
  </Stack>;
}
