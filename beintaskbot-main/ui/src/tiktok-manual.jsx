import React, {useEffect, useRef, useState} from "react";
import {Box, Button, Flex, Input, Stack, Text, Textarea} from "@chakra-ui/react";

const inbox = "https://www.tiktok.com/business-suite/messages";
const username = /^@?([a-z\d._]{1,24})$/i;
const uid = () => crypto.randomUUID();
const blank = () => ({id:uid(), body:"", version:0, saved:""});
const labels = {draft:"Черновик",sent:"Отправлено · проверено владельцем",not_sent:"Не отправлено · отмечено владельцем",
  imported:"Из файла TikTok",incoming:"Входящее · внесено владельцем"};

function exportConversations(file, owner) {
  const direct = file["Direct Message"] || file["Direct Messages"] || file;
  const sections = [direct, direct["Direct Messages"], direct["Chat History"]];
  const chats = sections.find(section => section?.ChatHistory)?.ChatHistory;
  if (!chats || typeof chats !== "object" || Array.isArray(chats)) throw Error("В JSON не найден раздел ChatHistory.");
  const result = [];
  for (const [name, messages] of Object.entries(chats)) {
    const match = /^Chat History with @?([a-z\d._]{1,24}):?$/i.exec(name) || username.exec(name);
    if (!match || !Array.isArray(messages)) continue;
    const peer = match[1].toLowerCase();
    const counts = new Map();
    const rows = [];
    for (const message of messages) {
      const sender = username.exec(String(message.From || ""))?.[1]?.toLowerCase();
      if (!message.Content || typeof message.Content !== "string" || !message.Content.trim()) continue;
      if (![peer,owner].includes(sender) || typeof message.Date !== "string") {
        throw Error("Проверьте, что файл принадлежит выбранному аккаунту и содержит личные переписки.");
      }
      const fingerprint = JSON.stringify([sender,message.Date,message.Content]);
      const occurrence = (counts.get(fingerprint) || 0) + 1;
      counts.set(fingerprint, occurrence);
      rows.push({sender,body:message.Content,date:message.Date,occurrence});
    }
    if (rows.length) result.push({peer,rows});
  }
  if (!result.length) throw Error("В файле нет распознанных текстовых сообщений.");
  return result;
}

function TikTokLink() {
  return <a href={inbox} target="_blank" rel="noopener noreferrer" className="outline"
    style={{textDecoration:"underline"}}>Открыть сообщения в TikTok ↗</a>;
}

export function TikTokManual({profile}) {
  const [account,setAccount] = useState(null), [name,setName] = useState("");
  const [dialogs,setDialogs] = useState([]), [moreDialogs,setMoreDialogs] = useState(false);
  const [thread,setThread] = useState(""), [peer,setPeer] = useState("");
  const [history,setHistory] = useState(null), [draft,setDraft] = useState(blank), [note,setNote] = useState("");
  const [archive,setArchive] = useState(null), [importPeer,setImportPeer] = useState("");
  const [busy,setBusy] = useState(false), [error,setError] = useState(""), [notice,setNotice] = useState("");
  const mounted = useRef(false), pending = useRef(false), lifetime = useRef(null);
  const noteKey = useRef(null);
  async function api(query={}, data) {
    if(!mounted.current) throw Error("Откройте карточку заново.");
    const params = new URLSearchParams({manual:"1", expected_tenant_id:profile.member.tenant_id,
      expected_user_id:String(profile.member.telegram_id), ...query});
    const response = await fetch("/api/platform/integrations/tiktok/dialogs?"+params, {
      credentials:"same-origin", cache:"no-store", signal:lifetime.current.signal, method:data?"POST":"GET",
      ...(data?{headers:{"Content-Type":"application/json"},body:JSON.stringify(data)}:{})
    });
    if (!response.ok) throw Error(({400:"Проверьте введённые данные и формат файла.",
      403:"Нет доступа.",404:"Аккаунт или диалог недоступен.",409:"Данные изменились или выбран другой аккаунт. Обновите карточку.",
      503:"Журнал TikTok временно недоступен."})[response.status] || "Не удалось сохранить или загрузить данные.");
    return response.json();
  }
  async function run(fn) {
    if (pending.current) return;
    pending.current=true; setBusy(true); setError(""); setNotice("");
    try { await fn(); } catch(e) { if(mounted.current) setError(e.message); }
    finally { pending.current=false; if(mounted.current) setBusy(false); }
  }
  async function list(after="") {
    const result=await api(after?{after}:{});
    if (!mounted.current) return;
    setAccount(result.handle || ""); setName(result.handle || result.expected || "");
    setDialogs(old=>after?[...old,...result.dialogs]:result.dialogs);
    setMoreDialogs(result.dialogs.length===100);
  }
  useEffect(()=>{mounted.current=true; lifetime.current=new AbortController();run(()=>list());
    return ()=>{mounted.current=false;lifetime.current.abort();};},[]);
  async function loadThread(id, reset=true) {
    const result=await api({thread:id});
    if (!mounted.current) return;
    setThread(id); setHistory(result);
    if(reset){
      const active = [...result.entries].reverse().find(row=>row.kind==="draft");
      setDraft(active?{...active,saved:active.body}:blank()); setNote(""); noteKey.current=null;
    }
  }
  function discardChanges() {
    return (draft.body===draft.saved && !note.trim()) || window.confirm("Перейти и сбросить несохранённый текст?");
  }
  async function saveDraft() {
    const result=await api({}, {action:"draft",thread,id:draft.id,version:draft.version,body:draft.body});
    setDraft({...draft,...result,saved:draft.body});
    await loadThread(thread,false);
  }
  async function finish(action) {
    await api({}, {action,thread,id:draft.id,version:draft.version});
    await loadThread(thread);
    setNotice(action==="sent"?"Результат ручной отправки сохранён.":"Сохранена отметка «Не отправлено».");
  }
  async function importChat() {
    const selected=archive.find(row=>row.peer===importPeer);
    let batch=[], size=0, result;
    const flush=async()=>{result=await api({}, {action:"import",peer:selected.peer,rows:batch});batch=[];size=0;};
    for (const row of selected.rows) {
      const bytes=new TextEncoder().encode(JSON.stringify(row)).length+1;
      if (batch.length && (size+bytes>29000 || batch.length===100)) await flush();
      batch.push(row); size+=bytes;
    }
    if(batch.length) await flush();
    await list(); await loadThread(result.thread);
    setNotice("История выбранного диалога загружена.");
  }
  const saved = draft.version>0 && draft.body===draft.saved;
  return <Stack gap="4" data-tiktok-manual="">
    {error && <Text role="alert" color="red.500">{error}</Text>}
    {notice && <Text role="status">{notice}</Text>}
    {account===null ? <Button variant="outline" disabled={busy} onClick={()=>run(()=>list())}>{busy?"Загрузка…":"Повторить"}</Button> :
    !account ? <>
      <Text>Войдите в TikTok в этом профиле браузера, затем подтвердите здесь имя своего аккаунта.</Text>
      <TikTokLink/>
      <label>Мой аккаунт TikTok<Input value={name} maxLength={25} onChange={e=>setName(e.target.value)} placeholder="@username"/></label>
      <Button disabled={busy||!username.test(name)} onClick={()=>run(async()=>{await api({},{action:"link",handle:name});await list();})}>Я вошёл в этот аккаунт</Button>
    </> : <>
      <Flex justify="space-between" gap="3" wrap="wrap"><Text fontWeight="bold">@{account} · ручной режим</Text><TikTokLink/></Flex>
      <label>Сохранённые диалоги<select style={{width:"100%"}} disabled={busy} value={thread} onChange={e=>{
        const id=e.target.value;if(id && discardChanges())run(()=>loadThread(id));}}>
        <option value="">{dialogs.length?"Выберите диалог":"Пока нет диалогов"}</option>
        {thread&&!dialogs.some(d=>d.thread===thread)&&<option value={thread}>{thread.replace(/^manual:/,"")}</option>}
        {dialogs.map(d=><option key={d.thread} value={d.thread}>{d.title||d.thread}</option>)}
      </select></label>
      {moreDialogs&&<Button disabled={busy} variant="outline" onClick={()=>run(()=>list(dialogs.at(-1).thread))}>Ещё диалоги</Button>}
      <details open={!dialogs.length||undefined}><summary>Добавить диалог или загрузить историю</summary>
        <Stack gap="3" mt="3">
          <label>Собеседник<Input value={peer} maxLength={25} onChange={e=>setPeer(e.target.value)} placeholder="@username"/></label>
          <Button disabled={busy||!username.test(peer)} onClick={()=>{if(discardChanges())run(async()=>{
            const result=await api({}, {action:"peer",peer});await list();await loadThread(result.thread);setPeer("");
          });}}>Открыть диалог в CRM</Button>
          <label>История TikTok в формате JSON<input type="file" accept=".json,application/json" disabled={busy} onChange={e=>{
            const file=e.target.files[0];e.target.value="";if(!file)return;
            run(async()=>{setArchive(null);if(file.size>32*1024*1024)throw Error("Выберите JSON переписки до 32 МБ.");
              const chats=exportConversations(JSON.parse(await file.text()),account);setArchive(chats);setImportPeer(chats[0].peer);});
          }}/></label>
          {archive&&<><label>Диалог из файла<select value={importPeer} onChange={e=>setImportPeer(e.target.value)}>
            {archive.map(chat=><option key={chat.peer} value={chat.peer}>@{chat.peer} ({chat.rows.length})</option>)}</select></label>
            <Button disabled={busy} onClick={()=>{if(discardChanges())run(importChat);}}>Загрузить выбранную переписку</Button></>}
        </Stack>
      </details>
      {history&&<>
        <Text fontWeight="bold">История</Text>
        {(history.more||history.more_cached)&&<Button disabled={busy} variant="outline" onClick={()=>run(async()=>{
          const args={thread};
          if(history.more)args.before=history.entries[0].id;
          if(history.more_cached)args.provider_before=String(history.cached[0].sequence);
          const older=await api(args);setHistory({...older,more:history.more&&older.more,more_cached:history.more_cached&&older.more_cached,
            entries:[...(history.more?older.entries:[]),...history.entries],cached:[...(history.more_cached?older.cached:[]),...history.cached]});
        })}>Загрузить раньше</Button>}
        {!history.entries.length&&!history.cached.length&&<Text color="app.muted">В CRM пока нет сохранённых сообщений этого диалога.</Text>}
        {history.cached.map(row=><Box key={row.message}><Text fontSize="xs">@{row.sender} · сохранено из TikTok</Text><Text whiteSpace="pre-wrap">{row.body}</Text></Box>)}
        {history.entries.map(row=><Box key={row.id} borderLeftWidth="2px" pl="3">
          <Text fontSize="xs" color="app.muted">{labels[row.kind]} {row.sender&&"· @"+row.sender} · {new Date(row.at).toLocaleString()}</Text>
          <Text whiteSpace="pre-wrap">{row.body}</Text>
          {row.kind==="draft"&&row.id!==draft.id&&<Button size="xs" disabled={busy} onClick={()=>{if(discardChanges())setDraft({...row,saved:row.body});}}>Выбрать черновик</Button>}
        </Box>)}
        <details><summary>Внести входящее сообщение</summary><Textarea value={note} maxLength={6000} aria-label="Входящее сообщение"
          onChange={e=>{setNote(e.target.value);noteKey.current=null;}}/>
          <Button disabled={busy||!note.trim()} onClick={()=>run(async()=>{noteKey.current ||= uid();
            await api({}, {action:"incoming",thread,id:noteKey.current,version:0,body:note});setNote("");noteKey.current=null;await loadThread(thread,false);
          })}>Сохранить входящее</Button></details>
        <label>Текст ответа<Textarea disabled={busy} value={draft.body} maxLength={6000} onChange={e=>setDraft({...draft,body:e.target.value})}/></label>
        <Flex gap="2" wrap="wrap"><Button disabled={busy||!draft.body.trim()||saved} onClick={()=>run(saveDraft)}>Сохранить черновик</Button>
          <Button variant="outline" disabled={busy||!saved} onClick={()=>run(async()=>{await navigator.clipboard.writeText(draft.body);
            setNotice("Текст скопирован. Вставьте его в нужный диалог в TikTok.");})}>Скопировать ответ</Button>
        </Flex>
        {saved&&<><TikTokLink/><Text>После проверки переписки в TikTok отметьте результат.</Text>
          <Flex gap="2" wrap="wrap"><Button disabled={busy} onClick={()=>run(()=>finish("sent"))}>Я проверил: отправлено</Button>
          <Button disabled={busy} variant="outline" onClick={()=>run(()=>finish("not_sent"))}>Не отправлено</Button></Flex></>}
      </>}
    </>}
  </Stack>;
}
