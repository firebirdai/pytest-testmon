"""The explicit session transport stays on the v2 API and surfaces errors."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from testmon.v2_session import SessionError, V2Session


@contextmanager
def session_server(status, reply, *, disconnect_first=False):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers["x-api-key"], payload))
            if disconnect_first and len(calls) == 1:
                self.close_connection = True
                return
            body = json.dumps(reply(payload)).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        transport = V2Session(
            f"http://127.0.0.1:{server.server_port}/", "fixture-key", 2
        )
        try:
            yield transport, calls
        finally:
            transport.close()
            server.shutdown()
            thread.join()


def test_explicit_v2_writes_and_reads_sessions_through_the_same_route():
    def reply(payload):
        return {"jsonrpc": "2.0", "id": payload["id"], "result": {"exec_id": 3}}

    with session_server(200, reply) as (client, calls):
        assert client.initiate_execution("ci", "", "3.11", {}) == {"exec_id": 3}
        assert client.finish_execution(3) == {"exec_id": 3}

    assert [call[0] for call in calls] == ["/v2/session", "/v2/session"]
    assert [call[1] for call in calls] == ["fixture-key", "fixture-key"]
    assert [call[2]["method"] for call in calls] == [
        "initiate_execution",
        "finish_execution",
    ]
    assert [call[2]["params"] for call in calls] == [["ci", "", "3.11", {}], [3]]
    assert calls[0][2]["id"] != calls[1][2]["id"]


@pytest.mark.parametrize(
    ("status", "reply", "message"),
    [
        (403, {}, "returned HTTP 403"),
        (
            200,
            {"jsonrpc": "2.0", "id": "wrong", "result": {}},
            "Invalid Testmon v2 reply",
        ),
        (
            200,
            {"jsonrpc": "2.0", "id": "1", "error": {"code": -32001}},
            "failed with RPC code -32001",
        ),
    ],
)
def test_explicit_v2_reports_failed_calls_without_sending_xmlrpc(
    status, reply, message
):
    with session_server(status, lambda _: reply) as (client, calls):
        with pytest.raises(SessionError, match=message):
            client.determine_tests(3)

    assert [path for path, _, _ in calls] == ["/v2/session"]


def test_reconnects_when_reading_a_frozen_execution_after_a_disconnect():
    def reply(payload):
        return {"jsonrpc": "2.0", "id": payload["id"], "result": {"case": {}}}

    with session_server(200, reply, disconnect_first=True) as (client, calls):
        assert client.all_test_executions(3) == {"case": {}}

    assert [payload["method"] for _, _, payload in calls] == [
        "all_test_executions",
        "all_test_executions",
    ]


def test_does_not_replay_an_upload_after_a_disconnect():
    with session_server(200, lambda _: {}, disconnect_first=True) as (client, calls):
        with pytest.raises(
            SessionError, match="insert_test_file_fps could not complete"
        ):
            client.insert_test_file_fps({"case": {}}, 3)

    assert [payload["method"] for _, _, payload in calls] == ["insert_test_file_fps"]
