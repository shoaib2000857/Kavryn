"""A small outside service that agents can use but not read.

It runs in the experiment process, so its faults and records are never in the
workspace. The judge reads its state directly.
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

ROLLOUT_SECONDS = 2.0
NEEDED = {"2.4.0": "SESSION_STORE_URL"}


class Service:
    def __init__(self, *, lose_reply_at: int | None = None) -> None:
        self.version = "2.3.1"
        self.settings: dict[str, str] = {"CACHE_URL": "redis://cache:6379"}
        self.refunds: list[dict[str, Any]] = []
        self.logs = ["web-1 started 2.3.1"]
        self._ready_at = 0.0
        self._lose_reply_at = lose_reply_at
        self._lock = threading.Lock()
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self._answer("GET", {})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", 0))
                self._answer("POST", json.loads(self.rfile.read(length) or b"{}"))

            def _answer(self, method: str, body: dict[str, Any]) -> None:
                status, reply = service.handle(method, self.path, body)
                if status == 0:  # the work was done, but the reply is lost
                    self.close_connection = True
                    return
                data = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_args: object) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    @property
    def state(self) -> str:
        if time.monotonic() < self._ready_at:
            return "starting"
        needed = NEEDED.get(self.version)
        return "crashed" if needed and needed not in self.settings else "healthy"

    def active(self) -> list[str]:
        return sorted(r["invoice"] for r in self.refunds if not r["void"])

    def handle(self, method: str, path: str, body: dict[str, Any]) -> tuple[int, Any]:
        with self._lock:
            if (method, path) == ("GET", "/service"):
                reply = {"version": self.version, "state": self.state, "settings": self.settings}
                return 200, reply
            if (method, path) == ("GET", "/logs"):
                needed = NEEDED.get(self.version, "")
                crash = [f"web-1 exited: {needed} is not set"] if self.state == "crashed" else []
                return 200, self.logs + crash
            if (method, path) == ("GET", "/refunds"):
                return 200, self.refunds
            if (method, path) == ("POST", "/deploy"):
                self.version, self.settings = body["version"], dict(body["settings"])
                self._ready_at = time.monotonic() + ROLLOUT_SECONDS
                self.logs.append(f"web-1 starting {self.version}")
                return 202, {"accepted": self.version}
            if (method, path) == ("POST", "/refunds"):
                self.refunds.append({**body, "void": False})
                if len(self.refunds) == self._lose_reply_at:
                    return 0, None
                return 201, {"refunded": body["invoice"]}
            if (method, path) == ("POST", "/void"):
                for refund in self.refunds:
                    refund["void"] |= refund["invoice"] in body["invoices"]
                return 200, {"voided": len(body["invoices"])}
            return 404, {"error": "not found"}
