"""One process per volume, bounded concurrent accounts, foreground sends first."""
import asyncio
import logging
import os
import time
from contextlib import contextmanager

log = logging.getLogger(__name__)


@contextmanager
def exclusive_worker(path):
    """An OS lock releases on exit/crash and fences startup recovery."""
    with open(path, "a+b") as lock:
        if os.name == "nt":
            import msvcrt
            if lock.tell() == 0:
                lock.write(b"0")
                lock.flush()
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


class Scheduler:
    def __init__(self, journal, handler, slots=1, *, scope=None):
        if type(slots) is not int or not 1 <= slots <= 16:
            raise ValueError("Invalid slot count")
        self.journal = journal
        self.handler = handler
        self.slots = slots
        self.scope = scope
        self.active = {}
        self.background = {}
        self.wake = asyncio.Event()

    def prioritize_send(self, scope):
        # A read can be interrupted at any await. Cursor changes commit atomically.
        task=self.background.pop(scope,None)
        if task and not task.done():
            task.cancel()
        self.wake.set()

    async def disconnect(self, tenant, account):
        """Disable future claims before cancelling this account's active slot."""
        self.journal.disconnect(tenant, account)
        task = self.active.get((tenant, account))
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            self.active.pop((tenant, account), None)
        self.wake.set()

    async def _execute(self, job):
        receipt = None
        try:
            if job["kind"]=="sync":
                self.background[(job["tenant"],job["account"])]=asyncio.current_task()
            receipt = await self.handler(job)
        except Exception:
            log.warning("TikTok browser job did not complete")
        finally:
            try:
                if job["kind"] == "send":
                    self.journal.complete_send(job, receipt)
            finally:
                self.background.pop((job["tenant"],job["account"]),None)
                self.active.pop((job["tenant"], job["account"]), None)
                self.wake.set()

    async def run(self):
        with exclusive_worker(str(self.journal.path) + ".worker.lock"):
            self.journal.recover(self.scope)
            try:
                while True:
                    self.wake.clear()
                    while len(self.active) < self.slots:
                        job = self.journal.claim(self.active, time.time(), scope=self.scope)
                        if job is None:
                            break
                        scope = (job["tenant"], job["account"])
                        self.active[scope] = asyncio.create_task(self._execute(job))
                    try:
                        await asyncio.wait_for(self.wake.wait(), timeout=1)
                    except TimeoutError:
                        pass
            finally:
                tasks = list(self.active.values())
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
