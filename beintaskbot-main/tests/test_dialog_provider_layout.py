"""Compare both source adapters in the shipped dialog workspace on deterministic data."""
import os
import re
import threading
from pathlib import Path
from http.server import ThreadingHTTPServer

import pytest
from playwright.sync_api import sync_playwright
from tenant_dialog_integrity_browser import BOOT, Handler, ROOT


class Workspace(Handler):
    def do_GET(self):
        if not self.path.startswith('/app?'):
            return super().do_GET()
        boot = BOOT.replace("window.tenantProfileSnapshot=profile", """
            profile.capabilities.tiktok_zernio_read={source_id:channel,dialogs:true,staff_read:true};
            profile.capabilities.dialog_company_binding=true;
            window.tenantProfileSnapshot=profile""")
        boot += """
        Object.assign(route,{lifecycle_enabled:true,lifecycle:{state:'accepted',operator_id:33},can_send:true,
          phone:'+994501234567',dialog_company_name:'Demo company'});
        const originalFetch=window.fetch;
        window.fetch=async(target,options)=>{
          const url=new URL(target,location.href),q=url.searchParams;
          if(url.pathname.endsWith('/dialog-company')){
            return new Response(JSON.stringify({success:true,company_set:{companies:[{id:tenant,name:'Demo company',revision:'1'}],
              active_company_id:tenant,can_manage:true,can_search_operator:false}}),{headers:{'Content-Type':'application/json'}});
          }
          if(!url.pathname.endsWith('/integrations/tiktok/zernio/dialogs/staff'))return originalFetch(target,options);
          const state={thread:'demo',peer:{verified:true,display_name:'Synthetic customer',username:'demo_peer'},
            journal_source_revision:'a'.repeat(64),work_state:'accepted',preview:'Synthetic preview',
            last_message_at:'2026-11-20T13:00:00Z',shadow:true};
          const history=messages.map((m,index)=>({message:String(index+1),
            outgoing:Number(!!index),body:m.body,sent_at:m.happened_at,attachments:[]}));
          const result=q.has('thread')?{...state,messages:history,read_only:true,can_reply:true,staff_work:true,
            work:{state:'accepted',revision:2},manual_reply:{version:1,work_revision:2},
            work_actions:['close'],next_before:null}:{shadow:true,dialogs:[state],next_before:null};
          return new Response(JSON.stringify(result),{headers:{'Content-Type':'application/json'}});
        };"""
        assets=['tenant-operator-i18n','tenant-dialog-company','tenant-dialog-composer','tenant-dialog-source-tabs','tenant-zernio-trial','tenant-operator-dialogs']
        html=re.sub(r'<script\b[^>]*>[\s\S]*?</script>','',(ROOT/'docs/tenant-app.html').read_text('utf8'))
        body=html.replace('</body>','<script>'+boot+'</script>'+''.join(
            '<script src="/assets/'+asset+'.js"></script>' for asset in assets)+'</body>').encode()
        self.send_response(200)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self,*args):
        pass


@pytest.mark.parametrize('width,height',[(1440,900),(390,844)])
@pytest.mark.parametrize('theme',['light','dark'])
def test_dialog_provider_layout(width,height,theme):
    server=ThreadingHTTPServer(('127.0.0.1',0),Workspace)
    thread=threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    output=os.getenv('DIALOG_SCREENSHOTS')
    try:
        with sync_playwright() as client:
            executable=os.getenv('PLAYWRIGHT_CHROMIUM_EXECUTABLE')
            browser=client.chromium.launch(**({'executable_path':executable,'args':['--no-sandbox']} if executable else {'channel':'chrome'}))
            page=browser.new_page(viewport={'width':width,'height':height},color_scheme=theme)
            try:
                url=f'http://127.0.0.1:{server.server_port}/app?view=dialogs&theme={theme}'
                for provider,selector in [('whatsapp','[data-open-operator]'),('tiktok','[data-zernio-list-row]')]:
                    if provider=='tiktok':
                        page.close()
                        page=browser.new_page(viewport={'width':width,'height':height},color_scheme=theme)
                    page.goto(url)
                    row=page.locator('#operatorRows '+selector).first
                    row.wait_for(timeout=15000)
                    assert row.locator('.operator-row-body > .operator-row-copy').count()==1
                    assert row.locator('.operator-row-body > .operator-row-meta').count()==1
                    assert row.locator('.operator-row-preview').text_content()=='Synthetic preview'
                    metrics=row.evaluate("""el=>{
                      const time=el.querySelector('time'),rect=el.getBoundingClientRect();
                      const range=document.createRange();range.selectNodeContents(time);
                      return {lines:range.getClientRects().length,overflow:time.getBoundingClientRect().right-rect.right};
                    }""")
                    assert metrics['lines']==1 and metrics['overflow']<=1
                    stem=f'{width}-{theme}-{provider}'
                    if output:
                        dest=Path(output);dest.mkdir(parents=True,exist_ok=True)
                        row.screenshot(path=str(dest/(stem+'-row.png')))
                    row.click()
                    page.locator('.operator-message').filter(has_text='Synthetic employee reply').first.wait_for()
                    composer=page.locator('.operator-composer:visible').first
                    assert composer.locator('textarea[rows="1"]').count()==1
                    if provider=='tiktok':
                        assert page.locator('[data-zernio-work]:visible').count()==1
                        assert page.locator('[data-zernio-reply] button[type="submit"]').count()==1
                    else:
                        assert composer.locator('.operator-composer-actions .operator-active-lifecycle-actions').count()==1
                        assert composer.locator('.operator-composer-actions button.operator-icon-action svg').count()>=1
                    if output:
                        page.screenshot(path=str(dest/(stem+'-chat.png')))
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
