"""The explicit session transport stays on the v2 API and surfaces errors."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import sleep

import pytest

from testmon.v2_session import SessionError, V2Session

pytest_plugins = ("pytester",)


@contextmanager
def session_server(
    status,
    reply,
    *,
    disconnect_first=False,
    timeout: float = 2,
    read_timeout: float | None = None,
):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers["x-api-key"], payload))
            if disconnect_first and len(calls) == 1:
                self.close_connection = True
                return
            body = json.dumps(reply(payload)).encode()
            self.send_response(status(len(calls)) if callable(status) else status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        transport = V2Session(
            f"http://127.0.0.1:{server.server_port}/",
            "fixture-key",
            timeout,
            read_timeout=read_timeout,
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
        (400, {}, "returned HTTP 400"),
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


def test_lost_upload_reply_replays_the_identical_result():
    def reply(payload):
        return {"jsonrpc": "2.0", "id": payload["id"], "result": None}

    with session_server(200, reply, disconnect_first=True) as (client, calls):
        client.insert_test_file_fps({"case": {"completed": True}}, 3)
    assert len(calls) == 2
    assert calls[0] == calls[1]


def test_lost_registration_reply_does_not_start_another_execution():
    with session_server(200, lambda _: {}, disconnect_first=True) as (client, calls):
        with pytest.raises(SessionError, match="initiate_execution could not complete"):
            client.initiate_execution("ci", "", "3.11", {})
    assert len(calls) == 1


def test_busy_server_recovers_during_a_result_upload(monkeypatch):
    def reply(payload):
        return {"jsonrpc": "2.0", "id": payload["id"], "result": None}

    # Exercise a mixed outage longer than the observed eleven seconds.
    waits = []
    monkeypatch.setattr("urllib3.util.retry.time.sleep", waits.append)
    statuses = iter([503, 502, 503, 504, 503, 200])
    with session_server(lambda _: next(statuses), reply) as (client, calls):
        client.insert_test_file_fps({"case": {"duration": 1.0}}, 3)
    assert len(calls) == 6
    assert all(call == calls[0] for call in calls)
    assert sum(waits) >= 15


def test_peer_advice_does_not_hold_dispatch_during_an_outage():
    with session_server(503, lambda _: {}) as (client, calls):
        peer = client.separate_connection(3)
        try:
            with pytest.raises(SessionError, match="returned HTTP 503"):
                peer.live_work(3, [], [])
        finally:
            peer.close()
    assert len(calls) == 1


@pytest.mark.parametrize("forced", [None, "restored", "directive"])
def test_ordinary_v2_xdist_uses_a_result_that_arrives_after_workers_start(
    pytester, monkeypatch, forced
):
    from testmon.process_code import read_source_sha

    pytest.importorskip("xdist")
    blocker = """
        from pathlib import Path
        from time import monotonic, sleep

        def test_first():
            Path("running").touch()
            deadline = monotonic() + 5
            while not Path("streamed").exists() and monotonic() < deadline:
                sleep(0.02)
            assert Path("streamed").exists()

        def test_second():
            pass

        def test_third():
            pass
    """
    target = "test_target.py::test_target"
    pytester.makepyfile(
        test_a=blocker,
        test_b=blocker,
        test_target=(
            ("# testmon: always-run\n" if forced == "directive" else "")
            + "def test_target(): assert False, 'target executed'"
        ),
    )
    if forced == "restored":
        pytester.makeconftest("""
            import pytest

            @pytest.hookimpl(trylast=True)
            def pytest_sessionstart(session):
                selection = session.config.pluginmanager.get_plugin("TestmonSelect")
                selection.deselected_files = []
                selection.deselected_tests = []
        """)
    root = pytester.path
    source_digest = read_source_sha(root / "test_target.py")[1]

    def reply(payload):
        method = payload["method"]
        result = {
            "initiate_execution": {
                "exec_id": 3,
                "packages_changed": False,
                "filenames": [],
            },
            "fetch_unknown_files": [],
            "determine_tests": {"affected": [], "failing": []},
            "all_test_executions": {target: {"duration": 0.1, "failed": False}}
            if forced == "restored"
            else {},
            "filenames": ["test_target.py"] if forced == "restored" else [],
            "fetch_saving_stats": [0] * 8,
        }.get(method)
        if method == "live_test_inputs":
            result = []
            if (root / "running").exists():
                (root / "streamed").touch()
            if (root / "streamed").exists() and target in payload["params"][1]:
                result = [
                    dict(
                        test_name=target,
                        fingerprint="finished",
                        verdict="passed",
                        path="test_target.py",
                        contents=source_digest,
                    )
                ]
        return {"jsonrpc": "2.0", "id": payload["id"], "result": result}

    monkeypatch.setenv("TMNET_API_KEY", "fixture-key")
    with session_server(200, reply) as (client, calls):
        result = pytester.runpytest_subprocess(
            "-n",
            "2",
            "--dist",
            "loadfile",
            "--testmon",
            "--tmnet",
            "-o",
            f"tmnet_url={client._url}",
        )
    result.assert_outcomes(passed=6, failed=int(forced is not None))
    queries = [
        payload for _, _, payload in calls if payload["method"] == "live_test_inputs"
    ]
    if forced is None:
        assert len(queries) >= 2
    else:
        assert queries and not any(target in call["params"][1] for call in queries)
    assert any(
        case.get("completed")
        for _, _, payload in calls
        if payload["method"] == "insert_test_file_fps"
        for case in payload["params"][0].values()
    )


def test_required_response_can_outlive_the_connect_budget():
    def reply(payload):
        sleep(0.25)
        return {"jsonrpc": "2.0", "id": payload["id"], "result": {"exec_id": 7}}

    with session_server(200, reply, timeout=0.1, read_timeout=2) as (client, calls):
        assert client.initiate_execution("ci", "", "3.11", {}) == {"exec_id": 7}
        assert len(calls) == 1


def test_upload_splits_large_wire_bodies_without_replaying_or_splitting_cases():
    def reply(payload):
        return {"jsonrpc": "2.0", "id": payload["id"], "result": None}

    reports = {
        f"test_a.py::test_{i}": {"deps": [{"filename": "é" * 190_000, "fsha": str(i)}]}
        for i in range(4)
    }
    with session_server(200, reply) as (client, calls):
        client.insert_test_file_fps(reports, 3)

    assert len(calls) > 1
    received = []
    for _, _, request in calls:
        batch, execution = request["params"]
        assert request["method"] == "insert_test_file_fps"
        assert execution == 3
        assert (
            len(json.dumps(request, separators=(",", ":")).encode()) <= 4 * 1024 * 1024
        )
        received.extend(batch.items())
    assert received == list(reports.items())


def test_first_upload_is_acknowledged_before_reading_the_tail():
    acknowledged = []

    def reply(payload):
        acknowledged.extend(payload["params"][0])
        return {"jsonrpc": "2.0", "id": payload["id"], "result": None}

    class Results(dict):
        def items(self):
            for index, item in enumerate(super().items()):
                if index == 3:
                    assert acknowledged
                yield item

    reports = Results({str(i): {"deps": ["a" * 2_100_000]} for i in range(4)})
    with session_server(200, reply) as (client, _):
        client.insert_test_file_fps(reports, 3)
    assert acknowledged == list(reports)
