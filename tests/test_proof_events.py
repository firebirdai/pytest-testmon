from types import SimpleNamespace

import pytest

from testmon.proof_events import ProofEvents

pytest_plugins = ("pytester",)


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
    assert calls[-1][0] == "certify"
    assert 'name="independent"' in calls[-1][1]["junit"]


@pytest.mark.parametrize("outcome", ["failed_teardown", "unexpected_pass"])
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
        if outcome == "failed_teardown" and when == "teardown":
            report.passed = False
        if outcome == "unexpected_pass" and when == "call":
            report.wasxfail = ""
        events.pytest_runtest_logreport(report)
    events.pytest_sessionfinish(SimpleNamespace(exitstatus=0))
    assert calls == []


def test_empty_execution_succeeds_only_if_every_managed_test_has_a_proof(
    monkeypatch, tmp_path
):
    import json

    receipt = tmp_path / "receipt.json"
    monkeypatch.setenv("TESTMON_V2_PROOF_RECEIPT", str(receipt))
    session = SimpleNamespace(exitstatus=pytest.ExitCode.NO_TESTS_COLLECTED)
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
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


def test_xdist_consumes_a_live_proof_before_dispatch(pytester, monkeypatch):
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
    pytester.makepyfile(
        test_a=independent,
        test_b=independent,
        test_joined="def test_joined():\n    raise AssertionError('shared test ran')",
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
        return [{"state": "joined", "fingerprint": "shared"}]

    def watch(events):
        deadline = monotonic() + 5
        while not Path("worker-started").exists() and monotonic() < deadline:
            sleep(0.01)
        if Path("worker-started").exists():
            events.notifications.put(node)
            Path("proof-delivered").touch()

    monkeypatch.setattr(ProofEvents, "call", plan)
    monkeypatch.setattr(ProofEvents, "watch_joined", watch)
    result = pytester.runpytest_inprocess(
        "-p", "testmon.proof_events", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret == pytest.ExitCode.OK
    result.assert_outcomes(passed=6)
    assert json.loads(receipt.read_text())["reused"] == [node]
