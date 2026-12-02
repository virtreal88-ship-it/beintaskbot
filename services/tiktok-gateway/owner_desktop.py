"""Single-app owner display. Only the Railway SSH tunnel can reach the viewer."""
import asyncio
import os
import secrets
import signal
import string
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from subprocess import DEVNULL, PIPE


VIEW_PORT = 16951
OWNER_LOGIN_SECONDS = 600


async def _configure(argv, data, output=DEVNULL):
    proc = await asyncio.create_subprocess_exec(*argv, stdin=PIPE, stdout=output, stderr=DEVNULL)
    await proc.communicate(data)
    if proc.returncode:
        raise RuntimeError("Owner display configuration failed")


@asynccontextmanager
async def _service(*argv):
    proc = await asyncio.create_subprocess_exec("setpriv", "--pdeathsig", "TERM", "--", *argv,
                                               start_new_session=True, stdin=DEVNULL,
                                               stdout=DEVNULL, stderr=DEVNULL)
    try:
        yield proc
    finally:
        # websockify forks one child per connection. Close existing viewers as well.
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except TimeoutError:
            os.killpg(proc.pid, signal.SIGKILL)
            await proc.wait()


@asynccontextmanager
async def owner_desktop(*, display_number=92, view_port=VIEW_PORT):
    display = f":{display_number}"
    with tempfile.TemporaryDirectory(prefix="owner-display-", dir="/dev/shm") as folder:
        root = Path(folder)
        auth = root / "Xauthority"
        auth.touch(mode=0o600)
        await _configure(["xauth", "-q", "-f", str(auth)],
                         f"add {display} . {secrets.token_hex(16)}\n".encode())
        # Classic RFB uses eight characters. Railway authentication is required independently.
        password = "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(8))
        key = root / "rfbauth"
        with key.open("xb") as out:
            await _configure(["tigervncpasswd", "-f"], (password + "\n").encode(), out)
        rfb = root / "rfb.sock"
        async with _service("Xtigervnc", display, "-auth", str(auth), "-nolisten", "tcp",
                            "-rfbport", "-1", "-rfbunixpath", str(rfb), "-rfbunixmode", "0600",
                            "-SecurityTypes", "VncAuth", "-PasswordFile", str(key),
                            "-MaxConnectionTime", str(OWNER_LOGIN_SECONDS), "-MaxDisconnectionTime", str(OWNER_LOGIN_SECONDS),
                            "-NeverShared", "-DisconnectClients=0", "-AcceptCutText=0", "-SendCutText=0",
                            "-SetPrimary=0", "-SendPrimary=0", "-geometry", "1120x800", "-depth", "24") as x11:
            async with asyncio.timeout(8):
                while not rfb.is_socket() or not Path(f"/tmp/.X11-unix/X{display_number}").is_socket():
                    if x11.returncode is not None:
                        raise RuntimeError("Owner display unavailable")
                    await asyncio.sleep(.05)
            async with _service("websockify", "--web", "/usr/share/novnc", "--unix-target", str(rfb),
                                f"127.0.0.1:{view_port}") as viewer:
                async with asyncio.timeout(6):
                    while True:
                        if viewer.returncode is not None:
                            raise RuntimeError("Private viewer unavailable")
                        await asyncio.sleep(.05)
                        try:
                            reader, writer = await asyncio.open_connection("127.0.0.1", view_port)
                        except OSError:
                            continue
                        writer.close()
                        await writer.wait_closed()
                        if viewer.returncode is None:
                            break
                yield {"DISPLAY": display, "XAUTHORITY": str(auth)}, password
