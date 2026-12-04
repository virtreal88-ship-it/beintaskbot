"""Actual Chrome PDF viewer, real scoped attachment handler and synthetic SQL data."""
import asyncio
from io import BytesIO
import os
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestServer
from pypdf import PdfWriter

import tenant_instagram_attachments as files
from test_instagram_work import A, GENERATION, PEER, PROFILE, SOURCE, THREAD, database, db, work, workspace

ROOT = Path(__file__).resolve().parents[1]


def test_native_pdf_tab_rechecks_access_and_keeps_crm_isolated(workspace,db,monkeypatch):
    stream=BytesIO()
    writer=PdfWriter()
    writer.add_blank_page(width=480,height=180)
    writer.write(stream)
    pdf=stream.getvalue()
    revision=work.source_revision(SOURCE,GENERATION,PEER)

    async def run():
        async def remote(request):
            if request.path=='/dialogs':
                return web.json_response({**workspace['dialog'],'thread':THREAD})
            assert request.query['generation']==GENERATION and request.query['peer']==PEER
            if request.query['message']=='html':
                return web.Response(body=b'<html>not a PDF</html>',content_type='application/pdf')
            return web.Response(body=pdf,content_type='application/pdf')

        async def revoke(request):
            db.execute('UPDATE saas_tenant_members SET active=false WHERE tenant_id=%s AND telegram_id=11',(A,))
            db.commit()
            return web.Response()

        async def page(request):
            return web.Response(text='<form><input><div class="operator-composer-actions"></div></form><main></main>'
                                     '<p></p><script src="/media.js"></script>',content_type='text/html')
        async def media_js(request):
            return web.FileResponse(ROOT/'docs/tenant-instagram-media.js')

        private=web.Application()
        private.router.add_get('/{path}',remote)
        async with TestServer(private) as gateway:
            monkeypatch.setattr(files,'target',lambda *_:(str(gateway.make_url('/dialogs')),{}))
            app=web.Application()
            app.router.add_get('/',page)
            app.router.add_get('/media.js',media_js)
            app.router.add_get('/api/platform/integrations/instagram/attachment',
                               files.handler(lambda _: {**PROFILE,'role':'owner','active':True},'https://crm.test'))
            app.router.add_post('/fixture/revoke',revoke)
            async with TestServer(app) as server:
                env={**os.environ,'PDF_TEST_ORIGIN':str(server.make_url('/')),'PDF_TEST_TENANT':A,
                     'PDF_TEST_THREAD':THREAD,'PDF_TEST_REVISION':revision}
                process=await asyncio.create_subprocess_exec('node',str(ROOT/'tests/instagram_pdf_preview.cjs'),
                    cwd=ROOT,env=env,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                stdout,stderr=await asyncio.wait_for(process.communicate(),60)
                assert process.returncode==0,(stdout+stderr).decode(errors='replace')
    asyncio.run(run())
