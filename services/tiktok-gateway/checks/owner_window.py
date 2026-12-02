"""Linux smoke test of the packaged noVNC client, private X display and sandboxed Chromium."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

from playwright.async_api import async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from browser_slot import open_browser
from owner_desktop import VIEW_PORT, owner_desktop
from profiles import ProfileVault


async def smoke():
    async with async_playwright() as api:
        with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
            vault = ProfileVault(Path(folder)/"store", Path(folder)/"scratch", os.urandom(32), cookies_only=True)
            scope = str(uuid4()), str(uuid4())
            async with owner_desktop() as (env, key), open_browser(api.chromium, vault, *scope,
                                                                   headless=False, display_env=env) as native:
                page = native.pages[0]
                await page.set_content("""<button style="position:fixed;inset:0" onclick="this.textContent='Focused'">Test</button>
                    <script>addEventListener('keydown', e=>{if(e.key==='x')document.querySelector('button').textContent='Received'});</script>""")
                viewer = await api.chromium.launch(channel="chromium",chromium_sandbox=True)
                try:
                    client = await viewer.new_page()
                    await client.goto(f"http://127.0.0.1:{VIEW_PORT}/vnc.html")
                    await client.evaluate("""async (key) => {
                        const {default:RFB}=await import('/core/rfb.js');
                        return await new Promise((resolve,reject)=>{
                            const host=document.createElement('div');
                            host.style='position:fixed;inset:0;z-index:999999';
                            host.id='owner-screen';document.body.appendChild(host);
                            const rfb=new RFB(host,'ws://'+location.host+'/websockify',{credentials:{password:key}});
                            rfb.addEventListener('securityfailure',()=>reject(Error('RFB auth failed')));
                            rfb.addEventListener('connect',()=>resolve(true));
                        });
                    }""", key)
                    await client.locator("#owner-screen canvas").click(position={"x":420,"y":300})
                    await page.get_by_text("Focused",exact=True).wait_for(timeout=5000)
                    await client.keyboard.press("x")
                    await page.get_by_text("Received",exact=True).wait_for(timeout=5000)
                finally:
                    await viewer.close()
            try:
                _, writer = await asyncio.open_connection("127.0.0.1",VIEW_PORT)
            except ConnectionRefusedError:
                return
            writer.close()
            raise AssertionError("Owner display was still listening after close")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(smoke(),45))
    print("Private viewer authenticated, operated the native browser and closed.")
