from types import SimpleNamespace

from testmon.proof_events import ProofEvents


def test_join_does_not_block_independent_work_and_reports_after_teardown(monkeypatch):
    manifest = {
        node: {"classname": "example", "name": node}
        for node in ("shared", "independent", "reused")
    }
    calls = []
    events = ProofEvents("http://localhost/v2/proofs", "test-key", manifest)

    def call(operation, payload):
        calls.append((operation, payload))
        if operation == "plan":
            return [{"state": "joined"}, {"state": "claimed"}, {"state": "reused"}]
        return {"state": "certified"}

    monkeypatch.setattr(events, "call", call)
    deselected = []
    config = SimpleNamespace(
        hook=SimpleNamespace(
            pytest_deselected=lambda *, items: deselected.extend(items)
        )
    )
    items = [SimpleNamespace(nodeid=node) for node in manifest]
    events.pytest_collection_modifyitems(None, config, items)
    assert [item.nodeid for item in items] == ["independent", "shared"]
    assert [item.nodeid for item in deselected] == ["reused"]
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(nodeid="independent", when=when, passed=True)
        )
    events.pytest_sessionfinish(None)
    assert calls[-1][0] == "certify"
    assert 'name="independent"' in calls[-1][1]["junit"]


def test_skipped_or_failed_teardown_is_never_published(monkeypatch):
    events = ProofEvents("http://localhost/v2/proofs", "test-key", {})
    events.owned.add("candidate")
    calls = []
    monkeypatch.setattr(events, "call", lambda *args: calls.append(args))
    for when in ("setup", "call", "teardown"):
        events.pytest_runtest_logreport(
            SimpleNamespace(nodeid="candidate", when=when, passed=when != "teardown")
        )
    events.pytest_sessionfinish(None)
    assert calls == []
