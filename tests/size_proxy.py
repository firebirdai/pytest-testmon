"""A pass-through to the real server that notes each request; it answers nothing itself."""

import http.client
import json
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Request:
    at: float
    method: str
    path: str
    run: str
    sent: int
    status: int


class Handler(BaseHTTPRequestHandler):
    def _forward(self) -> None:
        server = self.server
        assert isinstance(server, Proxy)
        at = time.monotonic()
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        upstream = http.client.HTTPConnection(server.upstream)
        headers = {k: v for k, v in self.headers.items() if k.lower() != "host"}
        upstream.request(self.command, self.path, body, headers)
        reply = upstream.getresponse()
        server.note(at, self.command, self.path, body, reply.status)
        self.send_response(reply.status)
        for key, value in reply.getheaders():
            if key.lower() not in ("transfer-encoding", "connection"):
                self.send_header(key, value)
        self.end_headers()
        try:
            while part := reply.read1(65536):
                self.wfile.write(part)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream.close()

    do_GET = do_PUT = do_POST = do_DELETE = _forward

    def log_message(self, format: str, *args: object) -> None:
        return


class Proxy(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def __init__(self, upstream: str) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.upstream = urlsplit(upstream).netloc
        self.requests: list[Request] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def note(self, at: float, method: str, path: str, body: bytes, status: int) -> None:
        parts = urlsplit(path).path.split("/")
        run = parts[3] if parts[1:3] == ["v2", "runs"] else ""
        sent = 0
        if parts[-1] == "exchanges" and body:
            sent = len(json.loads(body).get("objects") or ())
        self.requests.append(Request(at, method, path, run, sent, status))
