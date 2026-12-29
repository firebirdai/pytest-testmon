from types import SimpleNamespace

from testmon.file_inputs import FILE_INPUT_PREFIX, active_files, file_identity
from testmon.live_results import CompletedObservations, matching_results
from testmon.process_code import read_source_sha
from testmon.runtime_inputs import OPAQUE, audit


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


def phase(case, when, *, passed=True, required=(), closed=()):
    return SimpleNamespace(
        nodeid=case,
        when=when,
        passed=passed,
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


def test_failed_fixture_or_skipped_phase_cannot_complete_a_pass():
    observations = CompletedObservations()
    case = "test_a.py::test_a"
    closure = "test_a.py::test_b"
    for when in ("setup", "call", "teardown"):
        observations.record(phase(case, when, required=("fixture",)))
    known = {"filename": "test_a.py", "fsha": "a", "method_checksums": [1]}
    assert not observations.accept({case: dict(deps=[known])})
    observations.record(phase(closure, "teardown", passed=False, closed=("fixture",)))
    assert observations.accept({closure: dict(deps=[])})[case]["failed"]

    observations.record(phase(case, "setup", passed=False))
    observations.record(phase(case, "teardown"))
    assert "completed" not in observations.accept({case: dict(deps=[])})[case]


def test_runtime_read_tracks_the_file_and_a_subprocess_is_incomplete(tmp_path):
    source = tmp_path / "settings.json"
    source.write_text("{}")
    name = FILE_INPUT_PREFIX + source.name
    observed = {}
    token = active_files.set((tmp_path.resolve(), observed))
    try:
        audit("open", (str(source), "r", 0))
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
