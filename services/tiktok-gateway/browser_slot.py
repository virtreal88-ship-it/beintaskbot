"""Start a regular persistent Chromium context for the duration of one account's work."""
from contextlib import asynccontextmanager


@asynccontextmanager
async def open_browser(chromium, vault, tenant, account, *, channel="chromium", headless=True):
    with vault.open(tenant, account) as profile:
        context = await chromium.launch_persistent_context(
            str(profile),
            channel=channel,
            headless=headless,
            chromium_sandbox=True,
            accept_downloads=False,
        )
        try:
            yield context
        finally:
            # Closing flushes Chromium's profile before the vault replaces its encrypted snapshot.
            await context.close()
