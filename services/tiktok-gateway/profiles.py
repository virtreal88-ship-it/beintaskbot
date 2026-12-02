"""Encrypted persistent Chromium profiles. Work directories must live on protected storage."""
import contextlib
import io
import json
import os
import tarfile
import tempfile
from pathlib import Path
from uuid import UUID

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from scheduler import exclusive_worker

MAGIC = b"BTK1"
CHUNK = 256 * 1024
MAX_PROFILE = 512 * 1024 * 1024
CACHE_DIRS = {"Cache", "Code Cache", "GPUCache", "ShaderCache", "GrShaderCache", "Crashpad"}


class ProfileVault:
    def __init__(self, store, scratch, master_key, *, cookies_only=False):
        self.cookies_only = cookies_only
        if len(master_key) != 32:
            raise ValueError("A 32-byte profile key is required")
        self.store = Path(store).resolve()
        self.scratch = Path(scratch).resolve()
        self.store.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.scratch.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.master_key = master_key

    def _keep(self, name):
        if not self.cookies_only:
            return True
        # Linux Chromium cookie store; no form history, passwords, tab snapshots or web cache.
        return name in {root + suffix for root in ("Default/Cookies", "Default/Network/Cookies")
                        for suffix in ("", "-wal", "-journal")}

    @staticmethod
    def _cookie_key(data):
        keys = json.loads(data).get("os_crypt", {})
        return json.dumps({"os_crypt": {k: keys[k] for k in ("encrypted_key", "app_bound_encrypted_key")
                                        if isinstance(keys.get(k), str)}}).encode()

    def _scope(self, tenant, account):
        scope = (str(UUID(tenant)) + "." + str(UUID(account))).encode("ascii")
        key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                   info=b"beintaskbot/tiktok/profile/v1/" + scope).derive(self.master_key)
        return self.store / (scope.decode("ascii") + ".enc"), scope, key

    def _save(self, directory, dest, scope, key):
        nonce = os.urandom(12)
        encryptor = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
        encryptor.authenticate_additional_data(MAGIC + scope)
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as out:
            temp = Path(out.name)
        try:
            with temp.open("wb") as out:
                out.write(MAGIC + nonce)
                class Sink:
                    def write(self, data):
                        out.write(encryptor.update(data))
                        return len(data)

                size = 0
                with tarfile.open(fileobj=Sink(), mode="w|", dereference=True) as archive:
                    for base, dirs, names in os.walk(directory, followlinks=False):
                        base = Path(base)
                        dirs[:] = [d for d in dirs if d not in CACHE_DIRS and not (base / d).is_symlink()]
                        for name in names:
                            path = base / name
                            if name.startswith("Singleton") or path.is_symlink() or not path.is_file():
                                continue
                            relative = path.relative_to(directory).as_posix()
                            if self.cookies_only and relative == "Local State":
                                data = self._cookie_key(path.read_bytes())
                                info = tarfile.TarInfo(relative)
                                info.size = len(data)
                                archive.addfile(info, io.BytesIO(data))
                                continue
                            if not self._keep(relative):
                                continue
                            size += path.stat().st_size
                            if size > MAX_PROFILE:
                                raise ValueError("Profile size exceeds configured limit")
                            archive.add(path, arcname=path.relative_to(directory), recursive=False)
                out.write(encryptor.finalize())
                out.write(encryptor.tag)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, dest)
        finally:
            temp.unlink(missing_ok=True)

    def _restore(self, source, directory, scope, key):
        # No extraction until the full encrypted archive has authenticated.
        with source.open("rb") as inp, tempfile.TemporaryFile(dir=self.scratch) as plain:
            size = inp.seek(0, io.SEEK_END)
            if size < 32 or size > MAX_PROFILE + 64*1024*1024:
                raise ValueError("Invalid profile size")
            inp.seek(-16, io.SEEK_END)
            tag = inp.read(16)
            inp.seek(0)
            if inp.read(4) != MAGIC:
                raise ValueError("Invalid profile format")
            decryptor = Cipher(algorithms.AES(key), modes.GCM(inp.read(12),tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC + scope)
            remaining = size - 32
            while remaining:
                block = inp.read(min(CHUNK, remaining))
                if not block:
                    raise ValueError("Truncated profile")
                plain.write(decryptor.update(block))
                remaining -= len(block)
            plain.write(decryptor.finalize())
            plain.seek(0)
            with tarfile.open(fileobj=plain, mode="r:") as archive:
                for entry in archive:
                    if not entry.isfile():
                        raise ValueError("Unexpected profile entry")
                    if self.cookies_only and entry.name == "Local State":
                        (directory / "Local State").write_bytes(self._cookie_key(archive.extractfile(entry).read()))
                    elif self._keep(entry.name):
                        archive.extract(entry, directory, filter="data")

    @contextlib.contextmanager
    def open(self, tenant, account):
        dest, scope, key = self._scope(tenant, account)
        with exclusive_worker(dest.with_suffix(".lock")), tempfile.TemporaryDirectory(dir=self.scratch) as folder:
            directory = Path(folder)
            if dest.exists():
                self._restore(dest, directory, scope, key)
            yield directory
            # Caller must exit its Chromium context before reaching this point.
            self._save(directory, dest, scope, key)

    def exists(self, tenant, account):
        archive, _, _ = self._scope(tenant, account)
        return archive.is_file()

    def forget(self, tenant, account):
        dest, _, _ = self._scope(tenant, account)
        with exclusive_worker(dest.with_suffix(".lock")):
            dest.unlink(missing_ok=True)
