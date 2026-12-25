import json
from contextlib import contextmanager
from http.client import IncompleteRead
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from testmon.proof_events import ProofEvents

pytest_plugins = ("pytester",)


def test_watch_reconnects_for_unresolved_fingerprints_without_replaying_delivery(
    monkeypatch,
):
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
    events.joined = {"case_a", "case_b"}
    events.fingerprints = {"case_a": "first", "case_b": "second"}
    requests = []
    first = b'data: {"fingerprint":"first","evidence":"accepted"}\n'
    second = b'data: {"fingerprint":"second","evidence":"accepted"}\n'

    def interrupted():
        yield first
        raise IncompleteRead(b"")

    @contextmanager
    def open_watch(request, *, timeout):
        requests.append(json.loads(request.data)["fingerprints"])
        assert len(requests) <= 2
        if len(requests) == 1:
            yield interrupted()
        else:
            yield iter((first, b"data: \xff\n", b"data: []\n", second, second))

    monkeypatch.setattr("urllib.request.urlopen", open_watch)
    events.watch_joined()

    assert requests == [["first", "second"], ["second"]]
    assert events.notifications.get_nowait() == "case_a"
    assert events.notifications.get_nowait() == "case_b"
    assert events.notifications.empty()


def test_watch_does_not_retry_rejected_credentials(monkeypatch):
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
    events.joined = {"case"}
    events.fingerprints = {"case": "key"}
    requests = []

    def reject(*args, **kwargs):
        requests.append(args)
        assert len(requests) == 1
        raise HTTPError(
            "http://localhost/v2/proofs/watch", 403, "Forbidden", None, None
        )

    monkeypatch.setattr("urllib.request.urlopen", reject)
    events.watch_joined()
    assert len(requests) == 1
    assert events.notifications.empty()


def test_join_does_not_block_independent_work_and_reports_after_teardown(monkeypatch):
    manifest = {
        f"example.py::{node}": {
            "fact": f"example.py::{node}",
            "classname": "example",
            "name": node,
        }
        for node in ("shared", "independent", "reused")
    }
    calls = []
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)

    def call(operation, payload):
        calls.append((operation, payload))
        if operation == "plan":
            if payload["manifests"] == [manifest["example.py::reused"]]:
                return [{"state": "reused", "fingerprint": "third"}]
            return [
                {"state": "joined", "fingerprint": "first"},
                {"state": "claimed", "fingerprint": "second"},
                {"state": "reused", "fingerprint": "third"},
            ]
        return {"state": "certified", "fingerprint": "verified"}

    monkeypatch.setattr(events, "call", call)
    deselected = []
    config = SimpleNamespace(
        hook=SimpleNamespace(
            pytest_deselected=lambda *, items: deselected.extend(items)
        )
    )
    items = [SimpleNamespace(nodeid=node) for node in manifest]
    events.pytest_collection_modifyitems(None, config, items)
    assert [item.nodeid for item in items] == [
        "example.py::independent",
        "example.py::shared",
    ]
    assert [item.nodeid for item in deselected] == ["example.py::reused"]
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(nodeid="example.py::independent", when=when, passed=True)
        )
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=0))
    assert [operation for operation, _ in calls] == ["plan", "certify", "plan"]
    assert 'name="independent"' in calls[1][1]["junit"]


@pytest.mark.parametrize(
    "outcome", ["failed_teardown", "unexpected_pass", "skipped_subtest"]
)
def test_only_clean_passes_are_published(monkeypatch, outcome):
    manifest = {"candidate": {"classname": "example", "name": "candidate"}}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)
    events.owned.add("candidate")
    calls = []

    def record(*args):
        calls.append(args)
        return {"state": "certified", "fingerprint": "verified"}

    monkeypatch.setattr(events, "call", record)
    for when in ("setup", "call", "teardown"):
        report = SimpleNamespace(nodeid="candidate", when=when, passed=True)
        if outcome == "skipped_subtest" and when == "call":
            # A skipped subtest is followed by a passing report for its parent call.
            events.pytest_runtest_logreport(
                SimpleNamespace(nodeid="candidate", when="call", passed=False)
            )
        if outcome == "failed_teardown" and when == "teardown":
            report.passed = False
        if outcome == "unexpected_pass" and when == "call":
            report.wasxfail = ""
        events.pytest_runtest_logreport(report)
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=0))
    assert calls == []


def test_a_failure_is_reported_so_the_proof_can_be_withdrawn(monkeypatch):
    manifest = {"candidate": {"classname": "example", "name": "candidate"}}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)
    calls = []

    def reject(operation, payload):
        calls.append((operation, payload["junit"]))
        raise HTTPError("url", 422, "JUnitFailed", {}, None)

    monkeypatch.setattr(events, "call", reject)
    # This runner never claimed the test: a failure still has to reach the server.
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(
                nodeid="candidate",
                when=when,
                passed=when != "call",
                failed=when == "call",
            )
        )
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=1))
    assert [operation for operation, _ in calls] == ["certify"]
    assert "<failure" in calls[0][1]


def proof_run(pytester, monkeypatch, url):
    import json

    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "test_a.py::test_a": {
                    "fact": "test_a.py::test_a",
                    "classname": "test_a",
                    "name": "test_a",
                    "scope": "s",
                    "recipe": "r",
                    "revision": "v",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", url)
    monkeypatch.setenv("TMNET_API_KEY", "test-key")


def test_unreachable_proof_api_runs_the_tests(pytester, monkeypatch):
    pytester.makepyfile(test_a="def test_a():\n    pass")
    # Port 9 on loopback has no listener.
    proof_run(pytester, monkeypatch, "http://127.0.0.1:9/v2/proofs")
    result = pytester.runpytest_inprocess("-p", "testmon.proof_events")
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)


def test_busy_proof_api_at_publication_does_not_fail_the_run(pytester, monkeypatch):
    pytester.makepyfile(test_a="def test_a():\n    pass")
    proof_run(pytester, monkeypatch, "http://127.0.0.1:9/v2/proofs")

    def busy(_events, operation, _payload):
        if operation == "plan":
            return [{"state": "claimed", "fingerprint": "a"}]
        raise HTTPError("url", 503, "busy", {}, None)

    monkeypatch.setattr(ProofEvents, "call", busy)
    result = pytester.runpytest_inprocess("-p", "testmon.proof_events")
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)


def test_late_reuse_keeps_native_dependencies(pytester, monkeypatch):
    pytester.makepyfile(
        lib="def value():\n    return 1",
        test_a="from lib import value\n\ndef test_a():\n    assert value()",
    )
    pytester.runpytest_subprocess("--testmon").assert_outcomes(passed=1)
    pytester.makepyfile(lib="def value():\n    return 2")
    pytester.makeconftest(
        """
        from testmon.proof_events import ProofEvents

        def call(events, operation, payload):
            state = "reused" if payload.get("speculate") else "joined"
            return [{"state": state, "fingerprint": "a"}]

        ProofEvents.call = call
        """
    )
    with monkeypatch.context() as proofs:
        proof_run(pytester, proofs, "http://127.0.0.1:9/v2/proofs")
        result = pytester.runpytest_subprocess(
            "--testmon", "-p", "testmon.proof_events"
        )
        result.assert_outcomes(skipped=1)
    # Without the proof, the changed library must still select the test.
    pytester.runpytest_subprocess("--testmon").assert_outcomes(passed=1)


def test_empty_execution_succeeds_only_if_every_managed_test_has_a_proof(
    monkeypatch, tmp_path
):
    import json

    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    session = SimpleNamespace(exitstatus=pytest.ExitCode.NO_TESTS_COLLECTED)
    manifests = {name: {"fact": name} for name in ("a", "b")}
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifests)
    events.fingerprints = {"a": "a", "b": "b"}
    monkeypatch.setattr(
        events,
        "call",
        lambda _op, payload: [
            {"state": "reused", "fingerprint": item["fact"]}
            for item in payload["manifests"]
        ],
    )
    events.only_proofs = True
    events.requested = {"a", "b"}
    events.reused = {"a"}
    events.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED
    events.reused.add("b")
    events.pytest_sessionfinish(session)
    assert session.exitstatus == pytest.ExitCode.OK
    assert json.loads(receipt.read_text())["reused"] == ["a", "b"]


@pytest.mark.parametrize("field", ["fact", "classname", "name"])
def test_rejects_mismatched_test_identity_before_planning(field, monkeypatch):
    node = "tests/example.py::TestCase::test_one"
    manifest = {"fact": node, "classname": "tests.example.TestCase", "name": "test_one"}
    manifest[field] = "another_test"
    events = ProofEvents("http://localhost", "key", {node: manifest})
    monkeypatch.setattr(events, "call", lambda *_: pytest.fail("unexpected plan"))
    with pytest.raises(pytest.UsageError, match="identity"):
        events.pytest_collection_modifyitems(None, None, [SimpleNamespace(nodeid=node)])


def test_loadfile_controller_reuses_a_proof_and_publishes_worker_outcome(
    pytester, monkeypatch
):
    import json

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_cached="def test_cached():\n    raise AssertionError('cached test ran')",
        test_fresh="def test_fresh():\n    pass",
    )
    manifest = {}
    for name in ("test_cached", "test_fresh"):
        node = f"{name}.py::{name}"
        manifest[node] = {
            "fact": node,
            "classname": name,
            "name": name,
            "scope": "xdist",
            "recipe": "test",
            "revision": "source",
            "inputs": [],
        }
    manifest_path = pytester.path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest))
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest_path))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    publications = []

    def call(_events, operation, payload):
        if operation == "plan":
            return [
                {
                    "state": "reused" if item["name"] == "test_cached" else "claimed",
                    "fingerprint": item["name"],
                }
                for item in payload["manifests"]
            ]
        assert operation == "certify"
        publications.append(payload["manifest"]["name"])
        return {"state": "certified", "fingerprint": "test_fresh"}

    monkeypatch.setattr(ProofEvents, "call", call)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=1)
    assert publications == ["test_fresh"]
    assert json.loads(receipt.read_text())["reused"] == ["test_cached.py::test_cached"]


@pytest.mark.parametrize("last_state", ["joined", "unavailable", "different"])
@pytest.mark.parametrize("workers", [0, 2])
def test_withdrawn_proof_cannot_leave_a_successful_run(
    pytester, monkeypatch, last_state, workers
):
    import json

    if workers:
        pytest.importorskip("xdist")
    pytester.makepyfile(
        test_case="""
        def test_cached():
            raise AssertionError('the cached case ran')

        def test_fresh():
            from pathlib import Path
            Path('fresh-ran').touch()
        """
    )
    node = "test_case.py::test_cached"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_case",
                    "name": "test_cached",
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def call(_events, operation, payload):
        assert operation == "plan"
        if not (pytester.path / "fresh-ran").exists():
            return [{"state": "reused", "fingerprint": "original"}]
        if last_state == "unavailable":
            raise OSError("proof API unavailable")
        if last_state == "different":
            return [{"state": "reused", "fingerprint": "different"}]
        return [{"state": "joined", "fingerprint": "original"}]

    monkeypatch.setattr(ProofEvents, "call", call)
    args = ["-p", "testmon.proof_events"]
    if workers:
        args.extend(["-n", str(workers), "--dist", "loadfile"])
    result = pytester.runpytest_inprocess(*args)
    result.assert_outcomes(passed=1)
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    report = json.loads(receipt.read_text())
    assert report["reused"] == []
    assert report["invalidated"] == [node]


@pytest.mark.parametrize("cached_count", [0, 3])
def test_xdist_consumes_a_live_proof_before_dispatch(
    pytester, monkeypatch, cached_count
):
    import json
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    independent = """
        from pathlib import Path
        from time import monotonic, sleep

        def test_1():
            Path('worker-started').touch()
            deadline = monotonic() + 5
            while not Path('proof-delivered').exists() and monotonic() < deadline:
                sleep(0.01)
            assert Path('proof-delivered').exists()

        def test_2():
            pass

        def test_3():
            pass
    """
    # Three cached cases make this file the largest in xdist's initial queue.
    names = ["test_joined"] + [f"test_cached_{i}" for i in range(cached_count)]
    pytester.makepyfile(
        test_a=independent,
        test_b=independent,
        test_joined="\n".join(f"def {name}(): assert False" for name in names),
    )
    nodes = {f"test_joined.py::{name}": name for name in names}
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_joined",
                    "name": name,
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
                for node, name in nodes.items()
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def plan(_events, operation, payload):
        assert operation == "plan"
        return [
            {
                "state": "joined"
                if item["name"] == "test_joined" and not Path("worker-started").exists()
                else "reused",
                "fingerprint": item["name"],
            }
            for item in payload["manifests"]
        ]

    def watch(events):
        deadline = monotonic() + 5
        while not Path("worker-started").exists() and monotonic() < deadline:
            sleep(0.01)
        if Path("worker-started").exists():
            events.notifications.put("test_joined.py::test_joined")
            Path("proof-delivered").touch()

    monkeypatch.setattr(ProofEvents, "call", plan)
    monkeypatch.setattr(ProofEvents, "watch_joined", watch)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=6)
    assert json.loads(receipt.read_text())["reused"] == sorted(nodes)


def test_xdist_keeps_file_fixtures_local_and_reuses_a_late_proof(pytester, monkeypatch):
    import json
    from pathlib import Path
    from time import monotonic, sleep

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_file="""
            from pathlib import Path
            from time import monotonic, sleep
            import pytest

            @pytest.fixture(scope='module', autouse=True)
            def initialized_once():
                with Path('module-fixture').open('x') as marker:
                    marker.write('one worker')

            def test_first():
                Path('started').touch()
                deadline = monotonic() + 5
                while not Path('delivered').exists() and monotonic() < deadline:
                    sleep(0.01)
                assert Path('delivered').exists()

            def test_lookahead():
                pass

            def test_shared():
                pytest.fail('proof arrived while this test was still undispatched')

            def test_remaining():
                pass
        """,
        test_other="def test_other():\n    pass",
    )
    node = "test_file.py::test_shared"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_file",
                    "name": "test_shared",
                    "scope": "xdist",
                    "recipe": "test",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    receipt = pytester.path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    def plan(_events, operation, _payload):
        assert operation == "plan"
        return [
            {
                "state": "reused" if Path("delivered").exists() else "joined",
                "fingerprint": "shared",
            }
        ]

    def watch(events):
        deadline = monotonic() + 5
        while not Path("started").exists() and monotonic() < deadline:
            sleep(0.01)
        if Path("started").exists():
            events.notifications.put(node)
            Path("delivered").touch()

    monkeypatch.setattr(ProofEvents, "call", plan)
    monkeypatch.setattr(ProofEvents, "watch_joined", watch)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=4)
    assert json.loads(receipt.read_text())["reused"] == [node]


def test_xdist_requeues_the_unsent_file_tail_when_a_worker_crashes(
    pytester, monkeypatch
):
    import json

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_file="""
            import os
            from pathlib import Path

            def test_crash_once():
                if not Path('crashed').exists():
                    Path('crashed').touch()
                    os._exit(11)

            def test_lookahead():
                pass

            def test_tail():
                Path('tail-executed').touch()
        """,
    )
    manifest = pytester.path / "manifest.json"
    manifest.write_text(json.dumps({}))
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")

    result = pytester.runpytest_inprocess(
        "-p",
        "testmon.proof_events",
        "-n",
        "1",
        "--dist",
        "loadfile",
        "--max-worker-restart",
        "1",
    )
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.assert_outcomes(passed=3, failed=1)
    assert (pytester.path / "tail-executed").exists()


@pytest.mark.parametrize(
    ("retry_fingerprint", "retry_state", "accepted"),
    [
        ("shared", "speculative", True),
        ("shared", "joined", False),
        ("shared", "reused", False),
        ("different", "speculative", False),
    ],
)
def test_xdist_only_publishes_a_completed_joined_test_with_a_matching_claim(
    pytester, monkeypatch, retry_fingerprint, retry_state, accepted
):
    import json
    from threading import get_ident

    pytest.importorskip("xdist")
    pytester.makepyfile(
        test_joined="def test_joined():\n    pass",
        test_independent="def test_independent():\n    pass",
    )
    node = "test_joined.py::test_joined"
    manifest = pytester.path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "fact": node,
                    "classname": "test_joined",
                    "name": "test_joined",
                    "scope": "recovery",
                    "recipe": "pytest",
                    "revision": "source",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(pytester.path / "receipt.json"))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1")
    monkeypatch.setenv("TMNET_API_KEY", "test-key")
    controller = get_ident()
    published = []

    def call(_events, operation, payload):
        if operation == "plan" and not payload.get("speculate"):
            return [{"state": "joined", "fingerprint": "shared"}]
        assert get_ident() != controller
        if operation == "plan":
            return [{"state": retry_state, "fingerprint": retry_fingerprint}]
        assert operation == "certify"
        published.append(payload["manifest"]["fact"])
        return {"state": "certified", "fingerprint": "shared"}

    monkeypatch.setattr(ProofEvents, "call", call)
    monkeypatch.setattr(ProofEvents, "watch_joined", lambda _: None)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    result.assert_outcomes(passed=2)
    assert published == ([node] if accepted else [])
    receipt = json.loads((pytester.path / "receipt.json").read_text())
    assert receipt["certified"] == (["shared"] if accepted else [])
    assert not receipt["reused"]
