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
            profile.capabilities.tiktok_inbox=channel;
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
          if(!url.pathname.endsWith('/integrations/tiktok/dialogs'))return originalFetch(target,options);
          const state={thread:'demo',title:'Synthetic customer',state:'accepted',operator:'33',
            revision:1,unread:2,preview:'Synthetic preview',last_message_at:1792749660,
            dialog_company_name:'Demo company',confirmed_phone:'+994501234567',can_reply:true};
          const history=messages.map((m,index)=>({message:String(index+1),sender:index?'operator':'customer',
            outgoing:!!index,body:m.body,sent_at:Date.parse(m.happened_at)/1000,sequence:index+1}));
          const result=q.has('thread')?{messages:history,work:state,can_reply:true}:
            {dialogs:[state],related_documents_available:true};
          return new Response(JSON.stringify(result),{headers:{'Content-Type':'application/json'}});
        };"""
        assets=['tenant-operator-i18n','tenant-dialog-company','tenant-dialog-composer','tenant-dialog-source-tabs','tenant-tiktok-dialogs','tenant-operator-dialogs']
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
            browser=client.chromium.launch(channel='chrome')
            page=browser.new_page(viewport={'width':width,'height':height},color_scheme=theme)
            try:
                url=f'http://127.0.0.1:{server.server_port}/app?view=dialogs&theme={theme}'
                for provider,selector in [('whatsapp','[data-open-operator]'),('tiktok','[data-thread-key]')]:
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
