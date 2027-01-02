import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

KEY = "test-key"


class Body(dict):
    agent = ""  # who sent it


class FakeStore:
    """Follows the server's API contract. Records every request."""

    def __init__(self):
        self.requests, self.verdicts, self.override, self.fail = [], {}, None, 0
        self.records, self.shared = {}, {}
        self.claims, self.broken, self.now = {}, set(), time.monotonic
        self.on_request = None  # called with (path, body) before answering
        self.script: list[str] = []  # one answer for all questions, per ask, before override
        self.lock = threading.Lock()
        self.moved = 0  # request and response body bytes
        store = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                body = Body(body)
                body.agent = self.headers.get("User-Agent", "")
                status, reply = store.handle(self.path, body, self.headers.get("X-Api-Key"))
                data = json.dumps(reply).encode()
                with store.lock:
                    store.moved += int(self.headers["Content-Length"]) + len(data)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def handle(self, path, body, key):
        with self.lock:
            self.requests.append((path, body, time.monotonic()))
            if self.on_request:  # first: it may make this very request fail
                self.on_request(path, body)
            if key != KEY or self.fail or path in self.broken:
                self.fail = max(self.fail - 1, 0)
                return 500, {"message": "no"}
            if path == "/records":
                return 200, {
                    "records": [self.records.get(t, [])[:8] for t in body["tests"]],
                    "shared": {h: self.shared[h] for h in body.get("shared", []) if h in self.shared}}
            if path == "/claim":
                granted = []
                for q in body["questions"]:
                    piece = q["test"], q["fingerprint"]
                    holder, until = self.claims.get(piece, (None, 0))
                    free = holder in (None, body["holder"]) or until <= time.monotonic()
                    if free:
                        self.claims[piece] = body["holder"], time.monotonic() + body["ttl_seconds"]
                    granted.append(free)
                return 200, {"granted": granted}
            if path == "/ask":
                override = self.script.pop(0) if self.script else self.override
                return 200, {"answers": [
                    override or self.verdicts.get((q["test"], q["fingerprint"]), "unknown")
                    for q in body["questions"]]}
            self.shared.update(body.get("shared", {}))
            for proof in body["proofs"]:
                known = self.records.setdefault(proof["test"], [])
                if "record" in proof and proof["record"] not in known:
                    known.insert(0, proof["record"])
                if "fingerprint" in proof:  # server sentence 13: publishing releases the claim on that key
                    self.claims.pop((proof["test"], proof["fingerprint"]), None)
                if "fingerprint" in proof:
                    piece = proof["test"], proof["fingerprint"]
                    if self.verdicts.get(piece) != "failed":  # model rule 4: failed wins, in any order
                        self.verdicts[piece] = proof["verdict"]
            return 200, {"added": len(body["proofs"]), "present": 0}

    def proofs(self, file_proofs=False):
        """Published proofs, without the `<all passed>` ones unless asked for (sentences F1 to F7)."""
        return [
            p for path, body, _ in self.requests if path == "/publish" for p in body["proofs"]
            if file_proofs or not p["test"].endswith("::<all passed>")]

    def held(self):
        """The claims that have not expired or been released."""
        return [piece for piece, (_, until) in self.claims.items() if until > time.monotonic()]

    def sent_by(self, role):
        """The requests of the workers, or of the controller."""
        return [r for r in self.requests if r[1].agent == f"testtorrent-{role}"]

    def count(self, path=None):
        return sum(path in (None, p) for p, _, _ in self.requests)


class Project:
    def __init__(self, root: Path, env: dict):
        self.root, self.env = root, env
        root.mkdir()

    def write(self, **files):
        for name, text in files.items():
            (self.root / f"{name}.py").write_text(text)

    def start(self, *args, module="pytest", **env):
        return subprocess.Popen(
            [sys.executable, "-m", module, "-rA", *args], cwd=self.root, env=self.env | env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    def run(self, *args, **env):
        process = self.start(*args, **env)
        out = process.communicate(timeout=120)[0]
        return Result(process.returncode, out)


class Result:
    def __init__(self, code, out):
        self.code, self.out = code, out
        lines = [line for line in out.splitlines() if " executed, " in line and "by proof" in line]
        words = lines[-1].split() if lines else ["-1", "", "-1"]
        self.executed, self.proved = int(words[0]), int(words[2])

    def uncollected(self):
        """(files left out, tests proved without collecting), from the job's collection line."""
        import re
        found = re.search(r"collection: files=\d+ not-collected=(\d+) tests-proved-without-collecting=(\d+) .*store=ok", self.out)
        return int(found[1]), int(found[2])

    def reason(self, test):
        return next(l.split(": ", 1)[1] for l in self.out.splitlines() if l.startswith(f"{test}: "))

    def counts(self):
        import re
        return {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|skipped|error)\b", self.out.splitlines()[-1])}


@pytest.fixture
def store():
    fake = FakeStore()
    yield fake
    fake.server.shutdown()


@pytest.fixture
def environ(store, tmp_path):
    import os
    key = tmp_path / "key"
    key.write_text(KEY)
    key.chmod(0o600)
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TESTTORRENT_"))}
    return base | {"TESTTORRENT_STORE": store.url, "TESTTORRENT_API_KEY_FILE": str(key)}


@pytest.fixture
def project(environ, tmp_path):
    made = Project(tmp_path / "project", environ)
    made.write(
        lib="def one():\n    return 1\n\n\ndef two():\n    return 2\n",
        test_a="import lib\n\ndef test_one():\n    assert lib.one() == 1\n\ndef test_two():\n    assert lib.two() == 2\n")
    return made
