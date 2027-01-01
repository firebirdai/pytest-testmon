"""What the integrator's tests share: a relay that has the server refuse one request.

From conversation.md, "Start":

> Batches are numbered from 1 with no gaps, and a batch sent again returns the same receipts, so a lost reply is answered by sending it again.
"""

import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


@contextmanager
def refusing_one(url: str, route: str) -> Iterator[str]:
    """Relay to the server, refusing the first request whose path holds `route`; give the relay's URL."""
    refused: list[str] = []

    class Relay(BaseHTTPRequestHandler):
        """One request passed on, or refused."""

        def relay(self) -> None:
            """Answer the first matching request with a refusal and pass on every other."""
            body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
            if route in self.path and not refused:
                refused.append(self.path)
                return self.answer(500, {"Content-Type": "text/plain"}, b"refused by the test")
            kept = {name: value for name, value in self.headers.items() if name.lower() not in ("host", "connection")}
            sent = urllib.request.Request(f"{url}{self.path}", body or None, kept, method=self.command)
            try:
                with urllib.request.urlopen(sent, timeout=60) as reply:
                    self.answer(reply.status, dict(reply.headers), reply.read())
            except urllib.error.HTTPError as error:
                self.answer(error.code, dict(error.headers), error.read())

        def answer(self, status: int, headers: dict[str, str], body: bytes) -> None:
            """Send one reply."""
            self.send_response(status)
            for name, value in headers.items():
                if name.lower() not in ("content-length", "transfer-encoding", "connection"):
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *arguments: object) -> None:
            """Say nothing."""

        do_GET = do_POST = do_PUT = do_DELETE = relay

    server = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
