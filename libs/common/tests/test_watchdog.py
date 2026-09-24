"""The API supervisor: a server that dies is started again, and the reason is said plainly.

The supervised process here is a tiny HTTP server, not the gateway: what is being tested is the
watchdog's loop (start, wait for health, notice a death, restart, stop), and a real gateway would
only make it slow.
"""

from __future__ import annotations

import socket
import sys
import threading
import time

from pingala_common.watchdog import ACCESS_VIOLATION, Watchdog, exit_reason, health


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


#: A server that answers /healthz, then exits with the given code after the given seconds.
SERVER = """
import http.server, os, sys, threading, time
port, live_s, code = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = b'{"status":"ok","ups_version":"test","generation":{"isolation":"subprocess"}}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

server = http.server.HTTPServer(("127.0.0.1", port), H)
if live_s > 0:
    threading.Thread(target=lambda: (time.sleep(live_s), os._exit(code)), daemon=True).start()
server.serve_forever()
"""


class _FakeServerWatchdog(Watchdog):
    """Supervises the tiny server above instead of ``pingala preview``."""

    live_s: float = 1.0
    exit_code: int = 1

    def command(self) -> list[str]:
        return [sys.executable, "-c", SERVER, str(self.port), str(self.live_s), str(self.exit_code)]


def test_exit_reason_names_an_access_violation() -> None:
    assert "access violation" in exit_reason(ACCESS_VIOLATION - (1 << 32))
    assert "access violation" in exit_reason(ACCESS_VIOLATION)
    assert exit_reason(0) == "exited normally (code 0)"
    assert "0x0000002A" in exit_reason(42)
    assert exit_reason(None) == "still running"


def test_health_returns_none_when_nothing_is_listening() -> None:
    assert health(f"http://127.0.0.1:{_free_port()}/healthz", timeout_s=1.0) is None


def test_a_server_that_dies_is_started_again() -> None:
    port = _free_port()
    dog = _FakeServerWatchdog(port=port, interval_s=0.2, start_timeout_s=30.0, backoff_s=0.2)
    dog.live_s = 1.0
    dog.exit_code = ACCESS_VIOLATION - (1 << 32)  # the fault this supervisor exists for
    said: list[str] = []
    dog.say = said.append  # type: ignore[method-assign]

    thread = threading.Thread(target=dog.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 60
    while dog.restarts < 2 and time.monotonic() < deadline:
        time.sleep(0.2)
    dog._stop = True
    thread.join(timeout=30)

    assert dog.restarts >= 2, said
    assert any("access violation" in line for line in said), said
    assert any("is ready" in line for line in said), said
    assert any("starting it again" in line for line in said), said


def test_it_gives_up_after_the_restart_limit() -> None:
    port = _free_port()
    dog = _FakeServerWatchdog(
        port=port, interval_s=0.2, start_timeout_s=30.0, backoff_s=0.1, max_restarts=1
    )
    dog.live_s = 0.5
    said: list[str] = []
    dog.say = said.append  # type: ignore[method-assign]
    assert dog.run() == 1
    assert any("past the limit" in line for line in said), said
