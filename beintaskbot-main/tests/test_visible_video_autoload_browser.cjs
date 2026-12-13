const assert=require('node:assert/strict');
const {fixture,server,message,launch,deferred,wav}=require('./visible_media_fixture.cjs');
const http=require('node:http');

// Two seconds of synthetic WebM generated with ffmpeg color=c=blue:s=16x16:r=4:d=2.
const clip=Buffer.from('GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAKvEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEyTbuMU6uEHFO7a1OsggKZ7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjMuMS4xMDFXQYxMYXZmNjMuMS4xMDFEiYhAn0AAAAAAABZUrmvXrgEAAAAAAABO14EBc8WIfVYpcvQbusqcgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4JCwgRC6gRCagQJVsIRVuYEBVe6BAOwBAAAAAAAAAgAAElTDZ/pzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYzLjEuMTAxc3PVY8CLY8WIfVYpcvQbuspnyKBFo4dFTkNPREVSRIeTTGF2YzYzLjEuMTAxIGxpYnZweGfIoUWjiERVUkFUSU9ORIeTMDA6MDA6MDIuMDAwMDAwMDAwAB9DtnVA4ueBAKO8gQAAgLACAJ0BKhAAEAAARwiFhYiFhIgCAgJ1qgP4Agz9KAD+/00S//xYV/FhX8WFf/FhX/z8zu3F/OYAo5WBAPoAsQEABRCsABgAGFgv9AAIAACjlYEB9ACxAQAFEKwAGAAYWC/0AAgAAKOVgQLuALEBAAUQrAAYABhYL/QACAAAo5WBA+gAsQEABRCsABgAGFgv9AAIAACjlYEE4gCxAQAFEKwAGAAYWC/0AAgAAKOVgQXcALEBAAUQrAAYABhYL/QACAAAo5WBBtYAsQEABRAQFGAAYWC/0AAgAAAcU7trkbuPs4EAt4r3gQHxggGx8IED','base64');
const video=(id,direction)=>({...message(id,'video'),direction});
const text=i=>({...message('spacer-'+i,'text'),message_type:'text',body:'Synthetic conversation line '+i});

async function playAndSeek(f,srv,id){
 const player=f.card(id).locator('video');
 await f.page.waitForFunction(id=>document.querySelector('[data-chat-attachment="'+id+'"] video')?.readyState>=1,id);
 assert.equal(await player.evaluate(node=>node.paused&&!node.autoplay&&node.playsInline),true);
 assert.equal(await f.card(id).locator('[data-media-open]').isVisible(),false);
 assert.equal(await f.card(id).locator('[data-media-download]').count(),0);
 const count=srv.requests.length;
 await player.evaluate(async node=>{
  await node.play();
  node.pause();
  await new Promise(resolve=>{node.addEventListener('seeked',resolve,{once:true});node.currentTime=1.25;});
 });
 assert.equal(await player.evaluate(node=>node.currentTime),1.25);
 assert.equal(srv.requests.length,count,'play and seek use retained bytes');
}

async function transferIndicator(browser,kind,width){
 const tag='"authorized-local-'+kind+'"',id='transfer-'+kind,body=kind==='video'?clip:wav;
 let phase='cold',arrival=deferred(),headers=deferred(),end=deferred(),conditions=[];
 const native=http.createServer(async(req,res)=>{
  const q=new URL(req.url,'http://127.0.0.1').searchParams;
  assert.equal(q.get('message_id'),id);
  assert.equal(q.get('expected_user_id'),'33');
  if(phase==='cold'&&q.get('cache_only')==='1'){res.writeHead(204);res.end();return;}
  conditions.push(req.headers['if-none-match']||'');
  arrival.release();
  await headers.promise;
  if(res.destroyed)return;
  if(phase==='cached'){res.writeHead(304,{ETag:tag,'Cache-Control':'no-store'});res.end();return;}
  if(phase==='denied'){
   res.writeHead(403,{'Content-Type':'application/json','Cache-Control':'no-store'});
   res.end(JSON.stringify({error:'Synthetic permission revoked'}));return;
  }
  const middle=Math.floor(body.length/2);
  res.writeHead(200,{'Content-Type':kind==='video'?'video/webm':'audio/wav',
    'Content-Length':body.length,ETag:tag,'Cache-Control':'no-store'});
  res.write(body.subarray(0,middle));
  await end.promise;
  if(!res.destroyed)res.end(body.subarray(middle));
 });
 await new Promise(resolve=>native.listen(0,'127.0.0.1',resolve));
 let f;
 try{
  f=await fixture(browser,server(),{width,mobile:width===390,messages:[message(id,kind)],
    attachmentPassthrough:true,origin:'http://127.0.0.1:'+native.address().port});
  const status=f.card(id).locator('[data-media-load-status]');
  const player=f.card(id).locator(kind==='video'?'video[src^="blob:"]':'audio[src^="blob:"]');
  const stillQuiet=async label=>{
   const value=await f.card(id).evaluate(host=>[host.dataset.audioState,
    host.querySelector('[data-media-load-status]').textContent,host.querySelector('[data-media-open]').textContent].join('|'));
   assert.doesNotMatch(value,/(?:^loading\||loading[.…]|Загрузка|Yüklənir|%)/i,label);
  };
  const nextRequest=async()=>{
   let timer;
   try{
    await Promise.race([arrival.promise,new Promise((_,reject)=>{
      timer=setTimeout(()=>reject(Error(kind+' '+phase+' attachment request timed out')),8000);
    })]);
   }finally{clearTimeout(timer);}
  };
  const reopen=async()=>{
   await f.page.goto('http://127.0.0.1:'+native.address().port+'/app?view=dialogs');
   const ready=await Promise.race([
    arrival.promise.then(()=>true),f.page.locator('.operator-row').first().waitFor().then(()=>false)
   ]);
   if(!ready&&await f.card(id).count()===0)await f.page.locator('.operator-row').first().click();
   await nextRequest();
  };
  await f.open();await nextRequest();
  await stillQuiet('authorization / server response pending on a cold file');
  headers.release();
  await f.page.waitForFunction(id=>document.querySelector('[data-chat-attachment="'+id+'"] [data-media-load-status]')?.textContent.includes('%'),id);
  assert.match(await status.textContent(),/%/,'streamed bytes visibly report transfer progress');
  end.release();await player.waitFor({state:'attached'});
  assert.equal((await status.textContent()).trim(),'');
  phase='cached';arrival=deferred();headers=deferred();
  await reopen();
  await stillQuiet('a delayed 304 must not look like a file download');
  headers.release();await player.waitFor({state:'attached'});
  assert.equal((await status.textContent()).trim(),'');
  assert.deepEqual(conditions,['',tag],'there is only one binary delivery and one authorized 304 check');
  phase='denied';arrival=deferred();headers=deferred();
  await reopen();
  await stillQuiet('authority recheck before denial is not a transfer');
  const denied=f.page.waitForResponse(response=>response.url().includes('message_id='+id)&&response.status()===403);
  headers.release();await denied;
  // Wait through asynchronous generation invalidation and render; the prior
  // IndexedDB bytes must not be mounted after source access is denied.
  await f.page.waitForFunction(id=>{const host=document.querySelector('[data-chat-attachment="'+id+'"]');return !host||host.dataset.mediaPreviewState==='forbidden'||!host.querySelector('[data-media-open]')?.disabled;},id);
  assert.equal(await player.count(),0);
  assert.deepEqual(f.errors,[]);
 }finally{
  headers.release();end.release();
  await f?.context.close();
  native.closeAllConnections();await new Promise(resolve=>native.close(resolve));
 }
}

(async()=>{
 const browser=await launch();
 try{
  for(const width of [390,1280]){
   const srv=server();srv.video=clip;
   const first=await fixture(browser,srv,{width,mobile:width===390,messages:[video('incoming','incoming')]});
   try{
    await first.open();await playAndSeek(first,srv,'incoming');
    assert.deepEqual(srv.requests.map(req=>[req.cacheOnly,req.automatic]),[[true,false],[false,true]]);
    assert.equal(srv.upstream.length,1);assert.equal(srv.paidOrSend,0);assert.deepEqual(first.errors,[]);
   }finally{await first.context.close();}

   const cold=server();cold.video=clip;const gate=deferred();cold.gates.set('outgoing',gate);
   const scroll=await fixture(browser,cold,{width,mobile:width===390,messages:[text(0),...Array.from({length:22},(_,i)=>text(i+1)),
     video('outgoing','outgoing'),...Array.from({length:22},(_,i)=>text(i+23))]});
   try{
    await scroll.open();
    const top=scroll.page.locator('[data-message-id="spacer-0"]');
    await top.scrollIntoViewIfNeeded();
    assert.equal(cold.upstream.length,0,'out of view videos do not reach the provider');
    const auto=scroll.page.waitForRequest(req=>req.url().includes('message_id=outgoing')&&req.url().includes('auto_preview=1'));
    await scroll.card('outgoing').scrollIntoViewIfNeeded();await auto;
    const aborted=scroll.page.waitForEvent('requestfailed',{predicate:req=>req.url().includes('message_id=outgoing')&&req.url().includes('auto_preview=1')});
    await top.scrollIntoViewIfNeeded();await aborted;
    const resumed=scroll.page.waitForRequest(req=>req.url().includes('message_id=outgoing')&&req.url().includes('cache_only=1'));
    await scroll.card('outgoing').scrollIntoViewIfNeeded();await resumed;
    gate.release();
    await playAndSeek(scroll,cold,'outgoing');
    assert.equal(cold.upstream.length,1,'returning reuses the server flight or completed cache');
    assert.equal(cold.maxActive,1);assert.equal(cold.paidOrSend,0);assert.deepEqual(scroll.errors,[]);
   }finally{gate.release();await scroll.context.close();}
  }
  const srv=server();srv.video=clip;srv.status=503;
  const failure=await fixture(browser,srv,{messages:[video('retry-video','incoming')]});
  try{
   await failure.open();
   const retry=failure.card('retry-video').locator('[data-media-open]');
   await retry.waitFor();
   assert.match(await failure.card('retry-video').locator('[data-media-load-status]').textContent(),/Synthetic upstream failure/);
   srv.status=200;await retry.click();
   await playAndSeek(failure,srv,'retry-video');
   assert.equal(srv.upstream.length,2);
  }finally{await failure.context.close();}
  console.log('PASS cold video, scroll cancellation and return, 503 retry, playback and seek at phone and desktop widths');
  for(const [kind,width] of [['audio',390],['voice',1280],['ptt',390],['video',1280]])
   await transferIndicator(browser,kind,width);
  console.log('PASS WhatsApp audio, voice, PTT and video: cold body progress, silent delayed 304 and lost permission');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
