"""The real server for the sentence tests, and a wire between it and the client.

The server is the shipped image over an in-memory Fluree. The wire forwards every
request unchanged; a test may read what passed or break the connection.
"""

import gzip
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

IMAGE = os.environ.get("TESTTORRENT_TEST_IMAGE", "testmon-server:fresh")
DATABASE = "fluree/server:5.0.3"


def docker(*arguments, check=True):
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True)
    if check and done.returncode:
        raise RuntimeError(f"docker {arguments[0]}: {done.stderr[-2000:]}")
    return done.stdout


class Server:
    def __init__(self):
        name = f"tt-test-{uuid4().hex[:8]}"
        self.database, self.name, self.network = f"{name}-db", name, f"{name}-net"
        try:
            self.start()
        except BaseException:
            self.close()
            raise

    def start(self):
        docker("network", "create", self.network)
        docker(
            "run",
            "-d",
            "--name",
            self.database,
            "--network",
            self.network,
            DATABASE,
            "--memory",
        )
        settings = (
            "--network",
            self.network,
            "--tmpfs",
            "/tmp",
            "-e",
            "DATA_DIR=/tmp",
            "-e",
            f"PROOF_DB_URL=http://{self.database}:8090",
        )
        for _ in range(60):
            if docker("run", "--rm", *settings, IMAGE, "migrate", check=False):
                break
            time.sleep(0.5)
        docker("run", "--rm", *settings, IMAGE, "migrate")
        docker(
            "run", "-d", "--name", self.name, "-p", "127.0.0.1::8765", *settings, IMAGE
        )
        port = docker("port", self.name, "8765").split()[0].rsplit(":", 1)[1]
        self.url = f"http://127.0.0.1:{port}"
        for _ in range(100):
            try:
                urllib.request.urlopen(f"{self.url}/", timeout=1).close()
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                time.sleep(0.2)
        raise RuntimeError(docker("logs", self.name)[-2000:])

    def project(self):
        """The key of a project no other test has."""
        slug = f"t{uuid4().hex[:12]}"
        docker("exec", self.name, "testmon", "projects", "create", slug)
        made = docker(
            "exec",
            self.name,
            "testmon",
            "keys",
            "create",
            "--project",
            slug,
            "--name",
            "test",
            "--show-secret",
        )
        return made.split()[-1]

    def close(self):
        docker("rm", "-f", self.name, self.database, check=False)
        docker("network", "rm", self.network, check=False)


class Wire:
    """One test's connection to the server."""

    def __init__(self, upstream):
        self.upstream = upstream
        self.seen = []  # (method, path, key header, body)
        self.answered = []  # (method, path, status)
        self.failures = {}  # last path part before the number -> how many to refuse
        wire = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def forward(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if wire.refuses(self.path):
                    self.reply(503, {}, b"")
                    return
                wire.seen.append(
                    (
                        self.command,
                        self.path,
                        self.headers.get("X-API-Key"),
                        wire.decoded(self, body),
                    )
                )
                headers = {
                    k: v
                    for k, v in self.headers.items()
                    if k.lower() not in ("host", "connection", "content-length")
                }
                request = urllib.request.Request(
                    wire.upstream + self.path,
                    body or None,
                    headers,
                    method=self.command,
                )
                try:
                    with urllib.request.urlopen(request, timeout=30) as response:
                        if "event-stream" in response.headers["Content-Type"]:
                            self.relay(response)
                            return
                        self.reply(response.status, response.headers, response.read())
                except urllib.error.HTTPError as error:
                    self.reply(error.code, error.headers, error.read())

            def relay(self, response):
                """An event stream stays open: pass on each piece as it comes."""
                wire.answered.append((self.command, self.path, response.status))
                self.send_response(response.status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                try:
                    while piece := response.read1(65536):
                        self.wfile.write(piece)
                        self.wfile.flush()
                except OSError:
                    pass  # either end went away

            def reply(self, status, headers, body):
                wire.answered.append((self.command, self.path, status))
                if os.environ.get("TT_TRACE"):
                    plain = (
                        gzip.decompress(body)
                        if headers.get("Content-Encoding") == "gzip"
                        else body
                    )
                    with open(os.environ["TT_TRACE"], "a") as trace:
                        print(
                            self.command,
                            self.path[45:],
                            status,
                            plain[:400],
                            file=trace,
                        )
                self.send_response(status)
                for key, value in headers.items():
                    if key.lower() in (
                        "content-type",
                        "content-encoding",
                        "etag",
                        "location",
                        "retry-after",
                    ):
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_PUT = do_POST = do_DELETE = forward

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @staticmethod
    def decoded(handler, body):
        if handler.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return json.loads(body) if body else None

    def refuses(self, path):
        for part, left in self.failures.items():
            if left and f"/{part}" in path:
                self.failures[part] = left - 1
                return True
        return False

    def nodes(self):
        """Every node the client uploaded."""
        return [
            entry["node"]
            for method, path, _, body in self.seen
            if path.endswith("/exchanges") and body
            for entry in body.get("objects", [])
        ]

    def close(self):
        self.server.shutdown()
        self.server.server_close()
