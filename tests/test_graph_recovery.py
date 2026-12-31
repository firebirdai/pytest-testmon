from collections import Counter
from types import SimpleNamespace

from testmon.plan.core import Position
from testmon.run import ProofRun


def test_a_newer_required_failure_finishes_the_run_as_failed():
    outcomes = []
    http = SimpleNamespace(
        counts=Counter(),
        sent_bytes=Counter(),
        received_bytes=Counter(),
        retries=Counter(),
        close=lambda: None,
    )
    proof = object.__new__(ProofRun)
    proof.api = SimpleNamespace(
        http=http,
        complete=lambda version, cursor, batch, outcome: outcomes.append(outcome),
    )
    proof.publisher = SimpleNamespace(
        api=proof.api,
        close=lambda: None,
        position=3,
        peak_payload_objects=0,
    )
    proof.watch = SimpleNamespace(
        api=proof.api,
        close=lambda: None,
        reconciliations={},
    )
    proof.inputs = SimpleNamespace(file_reads=0, object_reads=0)
    proof.catalog = {}
    proof.plan = SimpleNamespace(
        fragments={"refined-question": {"state": "failed"}},
        position=Position("latest", "cursor"),
        refresh=lambda api, incremental: None,
    )
    proof.completion_failure = False
    proof._settled_at = None
    inspected = []
    assert proof.finish("pass", inspect=inspected.append) == "fail"
    assert not inspected
    assert outcomes == ["fail"]
    assert proof.completion_failure
