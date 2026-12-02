"""Start a regular persistent Chromium context for the duration of one account's work."""
from contextlib import asynccontextmanager
import json
import os


@asynccontextmanager
async def open_browser(chromium, vault, tenant, account, *, channel="chromium", headless=True, display_env=None):
    with vault.open(tenant, account) as profile:
        if display_env is not None:
            prefs = profile / "Default" / "Preferences"
            prefs.parent.mkdir(exist_ok=True)
            # The pairing vault restores only the cookie store. Do not offer to save credentials.
            prefs.write_text(json.dumps({"credentials_enable_service": False,
                                         "profile": {"password_manager_enabled": False},
                                         "autofill": {"profile_enabled": False, "credit_card_enabled": False}}))
        browser_env = None if display_env is None else {
            **{k: v for k, v in os.environ.items()
               if k in {"PATH","HOME","LANG","LC_ALL","TZ","LD_LIBRARY_PATH","TMPDIR","XDG_RUNTIME_DIR"}},
            **display_env}
        context = await chromium.launch_persistent_context(
            str(profile),
            channel=channel,
            headless=headless,
            env=browser_env,
            args=["--window-size=1100,770", "--window-position=0,0"] if display_env else None,
            no_viewport=bool(display_env),
            chromium_sandbox=True,
            accept_downloads=False,
        )
        try:
            yield context
        finally:
            # Closing flushes Chromium's profile before the vault replaces its encrypted snapshot.
            await context.close()
