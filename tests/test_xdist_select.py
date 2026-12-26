import json
import socket
import sqlite3

import pytest

from testmon.testmon_core import get_data_file_path

pytest_plugins = ("pytester",)

pytest.importorskip("xdist")


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_filtered_collection_keeps_observations_until_full_collection_confirms_removal(
    pytester, workers
):
    pytester.makeini("[pytest]\ntestpaths = test\nmarkers = journey: persisted journey")
    test_root = pytester.path / "test"
    test_root.mkdir()
    (test_root / "test_pr.py").write_text("def test_pr():\n    assert True\n")
    journey = test_root / "test_journey.py"
    journey.write_text(
        "import pytest\n\n@pytest.mark.journey\ndef test_journey():\n    assert 1 == 1\n"
    )
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=2)

    def observed_names():
        with sqlite3.connect(pytester.path / get_data_file_path()) as database:
            return {
                name
                for (name,) in database.execute("SELECT test_name FROM test_execution")
            }

    expected = {"test/test_journey.py::test_journey", "test/test_pr.py::test_pr"}
    assert observed_names() == expected
    journey.write_text(journey.read_text().replace("assert 1 == 1", "assert 2 == 2"))
    pytester.runpytest_subprocess(
        "--testmon", "--testmon-forceselect", "-m", "not journey", *workers
    ).assert_outcomes(passed=0, failed=0)
    assert observed_names() == expected
    pytester.runpytest_subprocess(
        "--testmon", "--testmon-forceselect", "test/test_pr.py", *workers
    ).assert_outcomes(passed=0, failed=0)
    assert observed_names() == expected

    journey.unlink()
    pytester.runpytest_subprocess("--testmon", "test", *workers).assert_outcomes(
        failed=0
    )
    assert observed_names() == {"test/test_pr.py::test_pr"}


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_controller_releases_coverage_after_saving_verdicts(pytester, workers):
    pytester.makepyfile(
        test_success="def test_success():\n    assert True\n",
        test_failure="def test_failure():\n    assert False\n",
    )
    pytester.makeconftest(
        """
        import json

        import pytest

        batches = []

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_logreport(report):
            if getattr(report, "nodes_files_lines", None):
                batches.append(report)

        @pytest.hookimpl(trylast=True)
        def pytest_sessionfinish(session):
            if hasattr(session.config, "workerinput"):
                return
            plugin = session.config.pluginmanager.get_plugin("TestmonCollect")
            receipt = {
                "batches": len(batches),
                "retained_payloads": sum(
                    bool(getattr(report, "nodes_files_lines", None))
                    for report in batches
                ),
                "pending_reports": len(plugin.reports),
            }
            (session.config.rootpath / "controller.json").write_text(json.dumps(receipt))
        """
    )
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(
        passed=1, failed=1
    )
    with sqlite3.connect(pytester.path / get_data_file_path()) as database:
        saved = database.execute(
            "SELECT test_name, failed FROM test_execution ORDER BY test_name"
        ).fetchall()
    assert saved == [
        ("test_failure.py::test_failure", 1),
        ("test_success.py::test_success", 0),
    ]
    receipt = json.loads((pytester.path / "controller.json").read_text())
    assert receipt["batches"] > 0
    assert receipt["retained_payloads"] == 0
    assert receipt["pending_reports"] == 0


@pytest.fixture
def testdir(pytester):
    pytester.makepyfile(
        dependency="""
            def value():
                return 1
        """,
        test_worker="""
            from dependency import value

            def test_worker_shares_the_controller_execution(request):
                assert value() == 1
                assert request.config.workerinput.get("testmon_exec_id") is not None
        """,
        test_unaffected="""
            def test_unaffected():
                pass
        """,
    )
    pytester.runpytest_inprocess("--testmon", "-n", "2").assert_outcomes(passed=2)
    return pytester


def test_selecting_workers_get_the_controller_execution(testdir):
    testdir.makepyfile(
        dependency="""
            def value():
                return 1 + 0
        """
    )
    result = testdir.runpytest_inprocess(
        "--testmon-nocollect", "--testmon-forceselect", "-n", "2"
    )
    result.assert_outcomes(passed=1)


def test_workers_follow_the_controller_to_local_storage(pytester, monkeypatch):
    """testmon.net unreachable: the controller falls back to .testmondata and so do the workers."""
    with socket.socket() as free:  # a port nobody listens on
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    pytester.makeini(f"[pytest]\ntmnet_url = http://127.0.0.1:{port}/\n")
    monkeypatch.setenv("TMNET_API_KEY", "irrelevant")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    pytester.makepyfile(test_a="def test_a():\n    pass\n")

    result = pytester.runpytest_inprocess("--tmnet", "-n", "2")

    result.assert_outcomes(passed=1)
    assert (pytester.path / get_data_file_path()).exists()
    timing = [
        json.loads(line.split("ci_testmon_startup ", 1)[1])
        for line in result.outlines
        if line.startswith("ci_testmon_startup ")
    ]
    (row,) = timing
    assert row["remote_requested"] is True
    assert row["used_remote"] is False
    assert row["collected_items"] == 1
    assert all(
        row[field] >= 0
        for field in (
            "prepare_seconds",
            "open_observations_seconds",
            "select_tests_seconds",
            "xdist_start_and_collect_seconds",
            "collection_sync_seconds",
        )
    )
