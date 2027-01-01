from types import SimpleNamespace
from typing import Literal

import pytest

from testmon.consumption import FILE_INPUT_PREFIX, active_files, file_identity
from testmon.live_results import CompletedObservations, matching_results
from testmon.process_code import read_source_sha
from testmon.consumption import OPAQUE, enable_runtime_audit
from testmon.consumption.runtime import audit


def row(case, fingerprint, verdict, path, contents):
    return dict(
        test_name=case,
        fingerprint=fingerprint,
        verdict=verdict,
        path=path,
        contents=contents,
    )


def test_live_result_requires_every_edge_and_rejects_matching_failure(tmp_path):
    case = "test_case.py::test_example"
    source = tmp_path / "test_case.py"
    source.write_text("def test_example(): pass\n")
    data = tmp_path / "fixture.txt"
    data.write_text("first")
    name = FILE_INPUT_PREFIX + data.name
    source_edge = row(case, "v1", "passed", source.name, read_source_sha(source)[1])
    data_edge = row(case, "v1", "passed", name, file_identity(tmp_path, name))
    records = [source_edge, data_edge]
    assert matching_results(records, [case], tmp_path, {}) == {case}

    changed_failure = [
        dict(edge, fingerprint="other", verdict="failed") for edge in records
    ]
    changed_failure[-1]["contents"] = "a different digest"
    assert matching_results(records + changed_failure, [case], tmp_path, {}) == {case}
    failure = [dict(edge, verdict="failed") for edge in records]
    assert not matching_results(records + failure, [case], tmp_path, {})

    data.write_text("changed")
    assert not matching_results(records, [case], tmp_path, {})


def phase(
    case: str,
    when: Literal["setup", "call", "teardown"],
    *,
    outcome: Literal["passed", "failed", "skipped"] = "passed",
    required: tuple[str, ...] = (),
    closed: tuple[str, ...] = (),
) -> pytest.TestReport:
    return pytest.TestReport(
        nodeid=case,
        location=(case.split("::")[0], 0, case),
        keywords={},
        longrepr=None,
        when=when,
        outcome=outcome,
        testmon_required_fixtures=required,
        testmon_closed_fixtures=closed,
    )


def test_pass_waits_for_finalizer_and_augments_its_graph():
    current, closing = "test_a.py::test_a", "test_b.py::test_b"
    observations = CompletedObservations()
    report = dict(deps=[dict(filename="test_a.py", fsha="a", method_checksums=[1])])
    for when in ("setup", "call", "teardown"):
        observations.record(phase(current, when, required=("fixture",)))
    assert observations.accept({current: report}) == {}
    for when in ("setup", "call", "teardown"):
        observations.record(
            phase(closing, when, closed=("fixture",) if when == "teardown" else ())
        )
    outcome = observations.accept(
        {
            closing: dict(
                deps=[dict(filename="test_b.py", fsha="b", method_checksums=[1])]
            )
        }
    )
    assert outcome[current]["completed"]
    assert {dep["filename"] for dep in outcome[current]["deps"]} == {
        "test_a.py",
        "test_b.py",
    }


@pytest.mark.parametrize("xfail", [False, True])
def test_skipped_setup_closing_previous_fixture_preserves_pass_unless_xfail(
    xfail: bool,
) -> None:
    observations = CompletedObservations()
    first, second = "test_a.py::test_case[a]", "test_a.py::test_case[b]"
    known = {"filename": "test_a.py", "fsha": "a", "method_checksums": [1]}
    for when in ("setup", "call", "teardown"):
        observations.record(phase(first, when, required=("fixture[a]",)))
    assert not observations.accept({first: dict(deps=[known])})

    setup = phase(second, "setup", outcome="skipped", closed=("fixture[a]",))
    if xfail:
        setup.wasxfail = "expected failure"
    observations.record(setup)
    observations.record(phase(second, "teardown"))
    results = observations.accept({second: dict(deps=[known])})
    assert results[first].get("failed", False) is xfail
    assert results[first].get("completed", False) is not xfail
    assert "completed" not in results[second]


def test_failed_fixture_or_skipped_phase_cannot_complete_a_pass():
    observations = CompletedObservations()
    case = "test_a.py::test_a"
    closure = "test_a.py::test_b"
    for when in ("setup", "call", "teardown"):
        observations.record(phase(case, when, required=("fixture",)))
    known = {"filename": "test_a.py", "fsha": "a", "method_checksums": [1]}
    assert not observations.accept({case: dict(deps=[known])})
    observations.record(
        phase(closure, "teardown", outcome="failed", closed=("fixture",))
    )
    assert observations.accept({closure: dict(deps=[])})[case]["failed"]

    observations.record(phase(case, "setup", outcome="skipped"))
    observations.record(phase(case, "teardown"))
    assert "completed" not in observations.accept({case: dict(deps=[])})[case]


def test_runtime_read_tracks_the_file_and_a_subprocess_is_incomplete(tmp_path, request):
    request.addfinalizer(enable_runtime_audit())
    source = tmp_path / "settings.json"
    source.write_text("{}")
    name = FILE_INPUT_PREFIX + source.name
    observed = {}
    token = active_files.set((tmp_path.resolve(), observed))
    try:
        assert source.read_text() == "{}"
        assert observed == {name: file_identity(tmp_path, name)}
        audit("subprocess.Popen", ("/usr/bin/true", ["true"], None, None))
        assert observed[OPAQUE] is None
    finally:
        active_files.reset(token)
    observations = CompletedObservations()
    case = "test_runtime.py::test_runtime"
    for when in ("setup", "call", "teardown"):
        observations.record(phase(case, when))
    record = dict(deps=[dict(filename=OPAQUE, fsha=None, method_checksums=[-1])])
    assert observations.accept({case: record}) == {case: record}


def test_live_scheduler_avoids_peer_files_without_waiting_or_splitting():
    from collections import deque

    pytest.importorskip("xdist")
    from testmon.proof_scheduler import LiveLoadFileScheduling

    busy_file = deque(["test_busy.py::test_first", "test_busy.py::test_second"])
    free_file = deque(["test_free.py::test_first", "test_free.py::test_second"])
    scheduler = object.__new__(LiveLoadFileScheduling)
    scheduler.results = SimpleNamespace(busy_scopes=lambda: frozenset({"test_busy.py"}))
    scheduler._unassigned = deque(
        [("test_busy.py", busy_file), ("test_free.py", free_file)]
    )

    assert scheduler.take_group() == ("test_free.py", free_file)
    assert scheduler.take_group() == ("test_busy.py", busy_file)


def test_live_scheduler_reports_assigned_lookahead_and_unassigned_candidates():
    from collections import deque

    pytest.importorskip("xdist")
    from testmon.proof_scheduler import LiveLoadFileScheduling

    reports = []

    def watch(names, *, active, candidates):
        reports.append((names, list(active), list(candidates)))

    running, looked_ahead, remainder, candidate = (
        "test_active.py::test_running",
        "test_active.py::test_lookahead",
        "test_active.py::test_undispatched",
        "test_other.py::test_candidate",
    )
    scheduler = object.__new__(LiveLoadFileScheduling)
    scheduler.assigned_work = {
        "worker": {"test_active.py": {running: False, looked_ahead: False}}
    }
    scheduler._remainder = {"worker": ("test_active.py", deque([remainder]))}
    scheduler._unassigned = deque([("test_other.py", deque([candidate]))])
    scheduler.results = SimpleNamespace(watch=watch)

    scheduler.plan_ahead()

    assert reports == [([remainder, candidate], [running, looked_ahead], [candidate])]


def test_live_work_bounds_reports_and_expired_or_failed_advice_is_unusable(tmp_path):
    from testmon.live_results import LOOKUP_SIZE, LiveResults
    from testmon.http import SessionError

    active = [f"test_running.py::test_{index}" for index in range(LOOKUP_SIZE + 1)]
    candidates = [f"test_other.py::test_{index}" for index in range(LOOKUP_SIZE + 1)]

    class PeerSession:
        def separate_connection(self, timeout):
            return self

        def live_work(self, execution, assigned, waiting):
            assert execution == 41
            assert list(assigned) == active[:LOOKUP_SIZE]
            assert list(waiting) == candidates[:LOOKUP_SIZE]
            return [waiting[0], "test_unrequested.py::test_unrequested"]

    results = LiveResults(PeerSession(), 41, tmp_path, lambda _: False)
    results.started = True
    results.watch([], active=active, candidates=candidates)
    results.report_work(results.active, results.candidates)
    assert results.busy_scopes() == {"test_other.py"}

    results.work_valid_until = 0.0
    assert not results.busy_scopes()

    def unavailable(*args):
        raise SessionError("unavailable")

    results.session.live_work = unavailable
    results.report_work(results.active, results.candidates)
    assert not results.busy_scopes()


def test_live_scheduler_varies_equal_size_file_order_without_reordering_cases():
    from collections import deque

    pytest.importorskip("xdist")
    from testmon.proof_scheduler import LiveLoadFileScheduling

    files = {
        f"test_{index}.py": deque(
            [f"test_{index}.py::test_first", f"test_{index}.py::test_second"]
        )
        for index in range(12)
    }
    scheduler = object.__new__(LiveLoadFileScheduling)
    scheduler.config = SimpleNamespace(option=SimpleNamespace(loadscopereorder=True))
    scheduler.results = SimpleNamespace(execution=41)
    scheduler.plan_ahead = lambda: None
    scheduler._unassigned = deque()

    scheduler.prepare_groups(files)
    first_order = list(scheduler._unassigned)
    scheduler._unassigned.clear()
    scheduler.results.execution = 42
    scheduler.prepare_groups(files)
    second_order = list(scheduler._unassigned)

    assert first_order != second_order
    assert dict(first_order) == dict(second_order) == files
