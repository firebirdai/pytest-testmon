"""API 1.2 client contracts tested at the authenticated HTTP boundary."""

import json
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from uuid import UUID

import pytest

from testmon.graph import Node
from testmon.graph.core import group
from testmon.evidence import Attempt, Contribution, Publisher
from testmon.run_api import BATCH_SIZE, RunAPI
from testmon.http import ApiSession, ResourceError


@contextmanager
def server_for(respond, *, disconnect_first=False):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def receive(self):
            size = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(size)) if size else None
            requests.append((self.command, self.path, dict(self.headers), body))
            if disconnect_first and len(requests) == 1:
                self.close_connection = True
                return
            status, content_type, value = respond(requests[-1])
            body = (
                value
                if isinstance(value, bytes)
                else (json.dumps(value).encode() if value is not None else b"")
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_PUT = do_POST = do_GET = do_DELETE = receive

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with closing(
                ApiSession(f"http://127.0.0.1:{server.server_port}", "fixture-key", 2)
            ) as client:
                yield RunAPI(client, "00000000-0000-4000-8000-000000000001"), requests
        finally:
            server.shutdown()
            thread.join()


def test_registration_retry_reuses_run_and_exact_payload():
    def respond(request):
        method, path, _, body = request
        assert method == "PUT" and path.endswith(
            "/00000000-0000-4000-8000-000000000001"
        )
        assert body == {"input": "1" * 64, "goals": "2" * 64, "environment": "ci"}
        return 200, "application/json", {"input": body["input"], "state": "syncing"}

    with server_for(respond, disconnect_first=True) as (api, requests):
        assert api.open("1" * 64, "2" * 64, "ci")["state"] == "syncing"
    assert len(requests) == 2
    assert requests[0] == requests[1]
    assert requests[0][2]["x-api-key"] == "fixture-key"


def test_attempt_and_observation_batches_are_atomic_pages():
    def respond(request):
        _, path, _, body = request
        receipts = [
            {"attempt": item["attempt"], "disposition": "start"}
            for item in body["items"]
        ]
        return 201, "application/json", {"data": receipts, "meta": {"nextCursor": None}}

    with server_for(respond) as (api, requests):
        items = [{"attempt": "attempt", "question": "question"}]
        assert api.reserve(7, items).data[0]["attempt"] == "attempt"
        assert api.observe(8, items).next_cursor is None
    assert requests[0][1].endswith("/attempts/7")
    assert requests[1][1].endswith("/observations/8")
    assert [request[3] for request in requests] == [{"items": items}] * 2


def test_first_upload_is_acknowledged_before_reading_the_tail(monkeypatch):
    dependencies = group("dependencies", [])
    question = Node.create(
        "question",
        {
            "rule": "test",
            "ruleVersion": "1",
            "phase": "body",
            "parameters": {},
            "outputs": {"outcome": "pytest-verdict"},
        },
        [("inputs", dependencies.id)],
    )
    objects = {dependencies.id: dependencies, question.id: question}
    accepted = []

    def respond(request):
        method, path, _, body = request
        if path.endswith("/exchanges"):
            changes = []
            for entry in body["objects"]:
                node = Node.verify(entry["id"], entry["node"])
                assert all(target in objects for _, target in node.edges)
                objects[node.id] = node
                changes.append({"type": "accepted", "id": node.id})
            missing = [ident for ident in body["roots"] if ident not in objects]
            changes.extend({"type": "need", "id": ident} for ident in missing)
            return (
                200,
                "application/json",
                {
                    "complete": not missing,
                    "changes": {"data": changes, "meta": {"nextCursor": None}},
                },
            )
        assert method == "PUT" and "/observations/" in path
        assert 0 < len(body["items"]) <= BATCH_SIZE
        receipts = []
        for item in body["items"]:
            observation = objects[item["evidence"]]
            assert (
                dict(observation.edges)["question"] == item["question"] == question.id
            )
            assert observation.object["value"]["generation"] == item["generation"]
            accepted.append(item["attempt"])
            receipts.append(
                {
                    "attempt": item["attempt"],
                    "decision": item["evidence"],
                    "disposition": "applied",
                }
            )
        return 201, "application/json", {"data": receipts, "meta": {"nextCursor": None}}

    with server_for(respond) as (api, _):
        monkeypatch.setattr("testmon.evidence.publisher.QUEUE_CAPACITY", 2 * BATCH_SIZE)
        monkeypatch.setattr("testmon.evidence.publisher.MAX_ITEMS", BATCH_SIZE)
        publisher = Publisher(
            api, {dependencies.id: dependencies, question.id: question}
        )
        tail = BATCH_SIZE + publisher.queue.maxsize + 1
        sent = []

        def contributions():
            for index in range(tail + 1):
                if index == tail:
                    assert publisher.position > 0
                    assert accepted
                identity = str(UUID(int=index + 1))
                attempt = Attempt(identity, question, index + 1, "start")
                evidence = Node.create(
                    "observation",
                    {"attempt": identity, "generation": index + 1, "outcome": "pass"},
                    [
                        ("declaration", question.id),
                        ("question", question.id),
                        ("dependencies", dependencies.id),
                    ],
                )
                sent.append(identity)
                yield Contribution(question, evidence, attempt, (evidence,))

        try:
            for item in contributions():
                publisher.put(item)
        finally:
            publisher.close()
        assert accepted == sent


def test_completion_uses_the_exact_plan_precondition_and_structured_problem():
    problem = {
        "type": "urn:testmon:problem:stale-plan",
        "status": 412,
        "title": "Stale plan",
        "detail": "Read the current version",
        "version": "p2",
    }

    def respond(request):
        _, path, headers, body = request
        assert path.endswith("/completion")
        assert headers["If-Match"] == '"p1"'
        assert body == {"eventCursor": "c1", "finalBatch": 6, "outcome": "pass"}
        return 412, "application/json", problem

    with server_for(respond) as (api, _):
        with pytest.raises(ResourceError) as result:
            api.complete("p1", "c1", 6, "pass")
    assert result.value.problem.type == problem["type"]
    assert result.value.problem.extensions == {"version": "p2"}


def test_stream_reconnect_passes_the_opaque_last_event_id():
    cursor = "opaque.cursor"
    delta = {
        "from": "p1",
        "version": "p2",
        "changes": {"data": [], "meta": {"nextCursor": None}},
    }

    def respond(request):
        method, path, headers, body = request
        assert method == "GET" and path.endswith("/events") and body is None
        assert headers["Last-Event-ID"] == cursor
        assert headers["accept"] == "text/event-stream"
        return (
            200,
            "text/event-stream",
            f"id: later\nevent: plan\ndata: {json.dumps(delta)}\n\n".encode(),
        )

    with server_for(respond) as (api, requests):
        events = list(api.events(cursor))
    assert len(requests) == 1
    assert [(event.id, event.kind, event.data) for event in events] == [
        ("later", "plan", delta),
    ]
