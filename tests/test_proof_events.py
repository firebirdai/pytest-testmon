from types import SimpleNamespace

import pytest

from testmon.proof_events import ProofEvents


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
