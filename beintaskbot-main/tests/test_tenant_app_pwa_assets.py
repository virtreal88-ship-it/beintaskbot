"""Exact /app PWA routes: public install metadata only, no CRM data cache route."""
import ast
import struct
import unittest
from pathlib import Path

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from tenant_web_assets import register_assets

ROOT = Path(__file__).resolve().parents[1]


class TenantAppPwaAssets(unittest.IsolatedAsyncioTestCase):
    async def test_manifest_worker_and_icons_are_app_scoped_and_uncached_by_http(self):
        app = web.Application()
        register_assets(app)
        async with TestClient(TestServer(app)) as client:
            manifest_response = await client.get('/app/manifest.webmanifest')
            self.assertEqual(manifest_response.status, 200)
            self.assertEqual(manifest_response.content_type, 'application/manifest+json')
            self.assertIn('no-store', manifest_response.headers['Cache-Control'])
            manifest = await manifest_response.json()
            self.assertEqual(manifest['id'], '/app')
            self.assertEqual(manifest['name'], 'BeinOne')
            self.assertEqual(manifest['short_name'], 'BeinOne')
            self.assertEqual(manifest['start_url'], '/app')
            self.assertEqual(manifest['scope'], '/app')
            self.assertEqual(manifest['display'], 'standalone')
            self.assertEqual({icon['sizes'] for icon in manifest['icons']}, {'192x192', '512x512'})
            self.assertTrue(all(icon['src'].startswith('/app/beinone-icon-') for icon in manifest['icons']))

            worker_response = await client.get('/app/pwa-sw.js')
            self.assertEqual(worker_response.status, 200)
            self.assertEqual(worker_response.headers.get('Service-Worker-Allowed'), '/app')
            self.assertIn('no-store', worker_response.headers['Cache-Control'])
            worker = await worker_response.text()
            self.assertIn("url.pathname.startsWith('/api/')", worker)
            self.assertIn("request.destination === 'document'", worker)
            self.assertIn('url.search || request.headers.has(\'authorization\')', worker)
            self.assertIn("SAFE_APP_ASSET.test(url.pathname)", worker)
            self.assertNotIn("'/api/wa/media/'", worker)

            for url, size in (('/app/pwa-icon-192.png', 192), ('/app/pwa-icon-512.png', 512),
                              ('/app/beinone-icon-192.png', 192), ('/app/beinone-icon-512.png', 512),
                              ('/app/apple-touch-icon.png?v=beinone', 180)):
                response = await client.get(url)
                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, 'image/png')
                blob = await response.read()
                self.assertGreater(len(blob), 1000)
                self.assertEqual(struct.unpack('>II', blob[16:24]), (size, size))
                self.assertEqual(blob, (ROOT / 'docs' / ('apple-touch-icon.png' if size==180 else f'icon-{size}.png')).read_bytes())
            for url in ('/favicon.ico', '/app/favicon.ico?v=beinone'):
                favicon = await client.get(url)
                self.assertEqual(favicon.status, 200)
                self.assertEqual(await favicon.read(), (ROOT / 'docs' / 'beinone-favicon.ico').read_bytes())
            wordmark = await client.get('/assets/beinone-wordmark.png')
            self.assertEqual(wordmark.status, 200)
            self.assertEqual(await wordmark.read(), (ROOT / 'docs' / 'beinone-wordmark.png').read_bytes())

    async def test_real_app_declares_own_manifest_and_pwa_registration_without_push_opt_in(self):
        html = (ROOT / 'docs' / 'tenant-app.html').read_text(encoding='utf-8')
        pwa_script = (ROOT / 'docs' / 'tenant-pwa.js').read_text(encoding='utf-8')
        self.assertIn('href="/app/manifest.webmanifest"', html)
        self.assertIn('href="/app/favicon.ico?v=beinone"', html)
        self.assertIn('href="/app/apple-touch-icon.png?v=beinone"', html)
        self.assertIn('src="/assets/beinone-wordmark.png" alt="BeinOne"', html)
        self.assertIn('src="/assets/tenant-pwa.js"', html)
        self.assertIn("register('/app/pwa-sw.js'", pwa_script)
        self.assertIn("scope: '/app'", pwa_script)
        self.assertNotIn('requestPermission', pwa_script)
        self.assertNotIn('pushManager', pwa_script)


    def test_public_pages_share_wordmark_and_favicon_without_renaming_login_product(self):
        for filename in ('landing.html', 'integration-en.html', 'integration-ru.html',
                         'auth.html', 'connector-landing.html',
                         'onboarding.html', 'integration-tour.html'):
            with self.subTest(page=filename):
                html=(ROOT / 'docs' / filename).read_text(encoding='utf-8')
                if filename == 'landing.html':
                    self.assertIn('<span class="brand-wordmark">Bein<span>One</span></span>', html)
                else:
                    self.assertIn('src="/assets/beinone-wordmark.png" alt="BeinOne"', html)
                self.assertIn('href="/app/favicon.ico?v=beinone"', html)
        auth=(ROOT / 'docs' / 'auth.html').read_text(encoding='utf-8')
        self.assertIn("connectProduct ? 'connect' : 'beintaskbot'", auth)
        self.assertIn("$('brand-product').textContent", auth)



class RetiredPublicDocumentation(unittest.IsolatedAsyncioTestCase):
    async def test_former_public_documentation_is_gone_and_not_cacheable(self):
        path = ROOT / 'bot.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        handlers = [
            node for node in tree.body
            if isinstance(node, ast.AsyncFunctionDef) and node.name == 'retired_documentation_page'
        ]
        routes = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute) and node.value.func.attr == 'add_get'
            and node.value.args and isinstance(node.value.args[0], ast.Constant)
            and node.value.args[0].value == '/documentation'
        ]
        self.assertEqual(len(handlers), 1)
        self.assertEqual(len(routes), 1)
        self.assertFalse((ROOT / 'docs' / 'documentation.html').exists())
        self.assertFalse((ROOT / 'documentation.html').exists())
        app = web.Application()
        # Use the production handler and route without starting webhook/background workers.
        scope = {'web': web, 'app_web': app}
        exec(compile(ast.Module(body=[*handlers, *routes], type_ignores=[]), str(path), 'exec'), scope)
        async with TestClient(TestServer(app)) as client:
            for method in ('GET', 'HEAD'):
                with self.subTest(method=method):
                    response = await client.request(method, '/documentation?legacy=1')
                    self.assertEqual(response.status, 410)
                    self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
                    self.assertEqual(await response.read(), b'')

