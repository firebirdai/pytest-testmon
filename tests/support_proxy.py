"""A forwarder between the client and the server that can break, for the tests of the conversation.

From conversation.md, "Start":

> Batches are numbered from 1 with no gaps, and a batch sent again returns the same receipts, so a lost reply is answered by sending it again.
"""

import http.client
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Forwarder:
    """Forward every request to the server, unless told to break it."""

    def __init__(self, upstream: str) -> None:
        """Listen on a port of its own in front of the server."""
        self.upstream = upstream.removeprefix("http://")
        self.lost = 0
        self._lose: list[tuple[str, str]] = []
        self._cut: list[str] = []
        self._seen: list[tuple[str, int]] = []
        self._open: list[tuple[str, list[socket.socket]]] = []
        self._lock = threading.Lock()
        forwarder = self

        class Handler(BaseHTTPRequestHandler):
            """Take one request and hand it to the forwarder."""

            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *arguments: object) -> None:
                """Say nothing."""

            def handle_any(self) -> None:
                """Forward the request."""
                forwarder.forward(self)

            do_GET = do_PUT = do_POST = do_DELETE = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def lose_reply(self, method: str, path: str) -> None:
        """Forward the next matching request, then close the connection in place of replying."""
        self._lose.append((method, path))

    def cut(self, path: str) -> None:
        """Close every connection on a matching path, open streams too, and refuse new ones."""
        with self._lock:
            self._cut.append(path)
            for opened, sockets in self._open:
                if re.search(path, opened):
                    for one in sockets:
                        try:
                            one.shutdown(socket.SHUT_RDWR)
                        except OSError:
                            pass

    def restore(self) -> None:
        """Let matching requests through again."""
        self._cut.clear()

    def statuses(self, path: str) -> list[int]:
        """List the statuses replied on matching paths."""
        return [status for seen, status in self._seen if re.search(path, seen)]

    def forward(self, handler: BaseHTTPRequestHandler) -> None:
        """Forward one request and stream its reply back, or break it as told."""
        body = handler.rfile.read(int(handler.headers.get("Content-Length") or 0))
        path = handler.path.split("?")[0]
        handler.close_connection = True
        if any(re.search(cut, path) for cut in self._cut):
            return
        lose = None
        with self._lock:
            for rule in self._lose:
                if rule[0] == handler.command and re.search(rule[1], path):
                    lose = rule
                    self._lose.remove(rule)
                    break
        upstream = http.client.HTTPConnection(self.upstream, timeout=120)
        headers = {name: value for name, value in handler.headers.items() if name.lower() != "connection"}
        upstream.request(handler.command, handler.path, body, headers)
        sending = upstream.sock
        reply = upstream.getresponse()
        self._seen.append((path, reply.status))
        if lose:
            reply.read()
            self.lost += 1
            handler.connection.shutdown(socket.SHUT_RDWR)
            return
        entry = (path, [sending, handler.connection])
        self._open.append(entry)
        try:
            handler.send_response_only(reply.status)
            for name, value in reply.getheaders():
                if name.lower() not in ("transfer-encoding", "connection", "content-length"):
                    handler.send_header(name, value)
            handler.send_header("Transfer-Encoding", "chunked")
            handler.send_header("Connection", "close")
            handler.end_headers()
            while data := reply.read1(65536):
                handler.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                handler.wfile.flush()
            handler.wfile.write(b"0\r\n\r\n")
        except (OSError, http.client.HTTPException, AttributeError):
            pass
        finally:
            self._open.remove(entry)
            upstream.close()
