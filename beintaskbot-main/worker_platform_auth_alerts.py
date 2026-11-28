"""DB-independent, bounded Telegram witness for CRM platform auth failures."""
import asyncio
from collections import deque
from datetime import datetime, timezone
from queue import Empty, Full, Queue
import threading
import time
from zoneinfo import ZoneInfo

import requests

_WINDOW_SECONDS = 90
_FAILURE_THRESHOLD = 3
_QUEUE_SIZE = 64
_AUTH_ROUTES = {"email_login", "me"}
_BAKU = ZoneInfo("Asia/Baku")
_active_witness = None


def install_witness(witness):
    """Install the process-local witness for the HTTP route wrappers."""
    global _active_witness
    _active_witness = witness


def observe_auth_response(action, request, status, response=None):
    witness = _active_witness
    if witness is not None:
        witness.observe_response(action, request, status, response)


class PlatformAuthWitness:
    """Aggregate only qualified auth route outcomes; never touches the database."""

    def __init__(self, *, token, recipient_id, origin, cookie_name, logger, sender=None):
        self.token = str(token or "")
        self.recipient_id = int(recipient_id)
        self.origin = str(origin or "").rstrip("/")
        self.cookie_name = str(cookie_name or "")
        self.logger = logger
        self.sender = sender
        self.events = Queue(maxsize=_QUEUE_SIZE)
        self.stop = threading.Event()
        self.thread = None
        self._failures = deque()
        self._incident = False
        self._incident_routes = set()
        self._recovered_routes = set()
        self._incident_notified = False
        self._queue_full_logged = False

    def _qualified(self, action, request):
        if action not in _AUTH_ROUTES:
            return False
        method = str(getattr(request, "method", "") or "").upper()
        headers = getattr(request, "headers", {}) or {}
        if action == "email_login":
            origin = str(headers.get("Origin") or "").rstrip("/")
            content_type = str(headers.get("Content-Type") or "").split(";", 1)[0].strip().casefold()
            return method == "POST" and origin == self.origin and content_type == "application/json"
        cookies = getattr(request, "cookies", {}) or {}
        return method == "GET" and bool(self.cookie_name and cookies.get(self.cookie_name))


    def _confirmed_recovery(self, action, request, response):
        if action == "me":
            # The handler returns 200 only after resolving the authenticated
            # member through the session cookie carried by this request.
            return self._qualified(action, request)
        if action == "email_login":
            # A multi-tenant chooser is an HTTP 200 but has not established a
            # session. Recover only after the handler issued the session cookie.
            cookies = getattr(response, "cookies", {}) or {}
            cookie = cookies.get(self.cookie_name) if self.cookie_name else None
            value = getattr(cookie, "value", cookie)
            return bool(value)
        return False

    def observe_response(self, action, request, status, response=None):
        """Nonblocking hook called after the exact handler outcome is known."""
        if not self._qualified(action, request):
            return
        if type(status) is not int:
            return
        kind = "failure" if status >= 500 else None
        if status == 200 and self._confirmed_recovery(action, request, response):
            kind = "success"
        if kind is None:
            return
        event = (kind, action, time.monotonic(), datetime.now(timezone.utc))
        try:
            self.events.put_nowait(event)
            self._queue_full_logged = False
        except Full:
            if not self._queue_full_logged:
                self.logger.warning("platform_auth_witness_queue_full")
                self._queue_full_logged = True

    def _notice(self, recovery, observed_at):
        local = observed_at.astimezone(_BAKU)
        time_text = local.strftime("%Y-%m-%d %H:%M Baku (UTC+4)")
        if recovery:
            return ("✅ Восстановление входа в CRM\n"
                    "Подтверждение: успешный ответ того же маршрута авторизации, где были отказы.\n"
                    f"Время: {time_text}\n"
                    "https://crm.pro.az/login")
        return ("⚠️ Сбой входа/сессии CRM\n"
                "Охват: общая платформа авторизации.\n"
                "Сигнал: не менее 3 серверных отказов на браузерных запросах за 90 секунд.\n"
                f"Время: {time_text}\n"
                "https://crm.pro.az/login")

    def _send(self, recovery, observed_at):
        message = self._notice(recovery, observed_at)
        try:
            if self.sender is not None:
                delivered = bool(self.sender(message))
            else:
                if not self.token or not self.recipient_id:
                    delivered = False
                else:
                    response = requests.post(
                        f"https://api.telegram.org/bot{self.token}/sendMessage",
                        json={"chat_id": self.recipient_id, "text": message,
                              "disable_web_page_preview": True},
                        timeout=(2, 4),
                    )
                    payload = response.json() if response.status_code == 200 else None
                    delivered = isinstance(payload, dict) and payload.get("ok") is True
        except Exception:
            delivered = False
        if not delivered:
            self.logger.warning("platform_auth_telegram_delivery_unknown")
        return delivered

    def _process(self, event):
        kind, action, observed_monotonic, observed_at = event
        cutoff = observed_monotonic - _WINDOW_SECONDS
        while self._failures and self._failures[0][0] < cutoff:
            self._failures.popleft()
        if kind == "failure":
            if self._incident:
                self._incident_routes.add(action)
                self._recovered_routes.discard(action)
                return
            self._failures.append((observed_monotonic, action))
            if len(self._failures) >= _FAILURE_THRESHOLD:
                self._incident = True
                self._incident_routes = {route for _, route in self._failures}
                self._recovered_routes.clear()
                self._incident_notified = self._send(False, observed_at)
        elif self._incident and action in self._incident_routes:
            self._recovered_routes.add(action)
            # A mixed login/session incident recovers only after each affected
            # action has produced its own confirmed success.
            if not self._incident_routes.issubset(self._recovered_routes):
                return
            # Never announce recovery for an incident alert Telegram did not
            # acknowledge. Keep an acknowledged incident open until its
            # recovery notice is itself acknowledged.
            if self._incident_notified and not self._send(True, observed_at):
                return
            self._incident = False
            self._incident_routes.clear()
            self._recovered_routes.clear()
            self._incident_notified = False
            self._failures.clear()

    def drain_pending_for_test(self):
        """Deterministic synthetic harness hook; production uses the worker thread."""
        while True:
            try:
                event = self.events.get_nowait()
            except Empty:
                return
            self._process(event)

    def start(self):
        if self.thread is not None and self.thread.is_alive():
            return True
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, name="platform-auth-witness", daemon=True)
        try:
            self.thread.start()
            self.logger.info("platform_auth_witness_started")
            return True
        except RuntimeError:
            self.logger.warning("platform_auth_witness_start_failed")
            return False

    def _run(self):
        while not self.stop.is_set() or not self.events.empty():
            try:
                event = self.events.get(timeout=0.2)
            except Empty:
                continue
            self._process(event)

    async def lifecycle(self, _app):
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, name="platform-auth-witness", daemon=True)
        try:
            self.thread.start()
            self.logger.info("platform_auth_witness_started")
        except RuntimeError:
            self.logger.warning("platform_auth_witness_start_failed")
            yield
            return
        try:
            yield
        finally:
            self.stop.set()
            self.thread.join(timeout=0.5)
            install_witness(None)
            self.logger.info("platform_auth_witness_stopped")
