"""The ordinary pytest hook observes inputs and preserves separate phase reports."""

import json
from importlib import metadata

from testmon.consumption import FILE_INPUT_PREFIX
from testmon.revision import PinnedInputs
from testmon.revision import PACKAGE_RECORD_PREFIX
from testmon.revision.packages import distribution_record
from testmon.evidence import OBSERVED

pytest_plugins = ("pytester",)


def capture(pytester):
    pytester.makeconftest(
        f"""
        import json
        from pathlib import Path
        from testmon.app.capture import PhaseCapture
        from testmon.evidence.reports import ReleasePhaseReports
        from testmon.evidence.reports import _PHASE_FIELDS
        from testmon.proof_events import SharedFixtureReports

        captured = []
        retained = []

        def pytest_configure(config):
            config.pluginmanager.register(PhaseCapture(config), "testmon-capture-observer")
            config.pluginmanager.register(ReleasePhaseReports(), "testmon-report-release")
            config.pluginmanager.register(SharedFixtureReports())

        def pytest_runtest_logreport(report):
            retained.append(report)
            captured.append({{
                "case": report.nodeid,
                "phase": report.when,
                "outcome": report.outcome,
                "reads": getattr(report, {OBSERVED!r}, {{}}),
                "required": getattr(report, "testmon_required_fixtures", []),
                "closed": getattr(report, "testmon_closed_fixtures", []),
            }})

        def pytest_sessionfinish(session):
            worker = getattr(session.config, "workerinput", None)
            if worker is not None:
                Path(f"retained-{{worker['workerid']}}.json").write_text(json.dumps({{
                    "total": len(retained),
                    "remaining": [
                        key for report in retained for key in _PHASE_FIELDS if key in vars(report)
                    ],
                }}))
                return
            graph = session.config.pluginmanager.get_plugin("testmon-capture-observer")
            Path("captured.json").write_text(json.dumps({{
                "phases": captured,
                "discovery": graph.collection,
            }}))
        """
    )


def test_worker_releases_sent_coverage_even_if_pytest_keeps_the_report(pytester):
    capture(pytester)
    pytester.makepyfile(
        test_handoff="""
        import pytest
        from pathlib import Path

        @pytest.fixture(scope="module")
        def observed():
            return Path("input.txt").read_text()

        def test_first(observed):
            assert observed == "value"

        def test_second(observed):
            assert observed == "value"
        """
    )
    (pytester.path / "input.txt").write_text("value")
    pytester.runpytest_subprocess("-n", "2").assert_outcomes(passed=2)
    workers = [
        json.loads(path.read_text()) for path in pytester.path.glob("retained-gw*.json")
    ]
    assert len(workers) == 2
    assert sum(worker["total"] for worker in workers) == 6
    assert all(worker["remaining"] == [] for worker in workers)
    reports = json.loads((pytester.path / "captured.json").read_text())["phases"]
    bodies = [report for report in reports if report["phase"] == "call"]
    assert {report["case"] for report in bodies} == {
        "test_handoff.py::test_first",
        "test_handoff.py::test_second",
    }
    assert all(FILE_INPUT_PREFIX + "input.txt" in report["reads"] for report in bodies)


def test_actual_branch_reports_only_the_selected_read(pytester):
    capture(pytester)
    pytester.makepyfile(
        test_case="""
        from pathlib import Path

        def test_choose():
            if Path("guard.txt").read_text().strip() == "A":
                assert Path("A.txt").read_text() == "yes"
            else:
                assert Path("B.txt").read_text() == "yes"
        """
    )
    for selected, unselected in (("A", "B"), ("B", "A")):
        (pytester.path / "guard.txt").write_text(selected)
        for path in ("A", "B"):
            (pytester.path / f"{path}.txt").write_text("yes")
        pytester.runpytest_subprocess().assert_outcomes(passed=1)
        reports = json.loads((pytester.path / "captured.json").read_text())["phases"]
        read = next(report["reads"] for report in reports if report["phase"] == "call")
        assert FILE_INPUT_PREFIX + selected + ".txt" in read
        assert FILE_INPUT_PREFIX + unselected + ".txt" not in read
        assert FILE_INPUT_PREFIX + "guard.txt" in read


def test_dynamic_collection_reports_the_file_it_read(pytester):
    capture(pytester)
    (pytester.path / "count.txt").write_text("2")
    pytester.makepyfile(
        test_dynamic="""
        import pytest
        from pathlib import Path

        @pytest.mark.parametrize("number", range(int(Path("count.txt").read_text())))
        def test_number(number):
            assert number >= 0
        """
    )
    pytester.runpytest_subprocess().assert_outcomes(passed=2)
    result = json.loads((pytester.path / "captured.json").read_text())
    assert FILE_INPUT_PREFIX + "count.txt" in result["discovery"]["test_dynamic.py"]


def test_earlier_body_report_precedes_a_real_shared_fixture_failure(pytester):
    capture(pytester)
    pytester.makepyfile(
        test_fixture="""
        import pytest

        @pytest.fixture(scope="module", autouse=True)
        def shared():
            yield
            raise ValueError("actual cleanup failure")

        def test_first():
            pass

        def test_second():
            pass
        """
    )
    pytester.runpytest_subprocess().assert_outcomes(passed=2, errors=1)
    reports = json.loads((pytester.path / "captured.json").read_text())["phases"]
    first = next(
        row
        for row in reports
        if row["case"].endswith("test_first") and row["phase"] == "call"
    )
    closing = next(
        row
        for row in reports
        if row["phase"] == "teardown" and row["outcome"] == "failed"
    )
    assert first["outcome"] == "passed"
    assert set(first["required"]).intersection(closing["closed"])
    assert reports.index(first) < reports.index(closing)


def test_runtime_scopes_and_package_artifacts_are_independently_pinned(tmp_path):
    first = PinnedInputs.read(tmp_path, "ci")
    first.seal("ci", "runtime-one")
    second = PinnedInputs.read(tmp_path, "ci")
    second.seal("ci", "runtime-two")
    assert first.runtime_context.id != second.runtime_context.id
    slot = PACKAGE_RECORD_PREFIX + "pytest"
    expected = distribution_record(metadata.distribution("pytest"))
    package1, witness = first.resolve(slot, expected)
    package2, _ = second.resolve(slot, expected)
    assert witness is None
    assert package1 == package2
    assert package1.object["value"]["type"] == "installed-package-record"
    assert first.resolve(slot, "0" * 64) == (None, None)
