import json
import os
from collections.abc import Callable
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from testmon.db import DB
from testmon.live_results import InputRow

pytest_plugins = ("pytester",)

pytest.importorskip("xdist")


@pytest.fixture
def v2_run(pytester, monkeypatch):
    database = pytester.path.parent / f"{pytester.path.name}.sqlite"
    (pytester.path / ".pytest_cache").mkdir()
    (pytester.path / "__pycache__").mkdir()
    monkeypatch.setenv("TMNET_API_KEY", "fixture-key")

    calls = []
    live_inputs: Callable[[list[str]], list[InputRow]] | None = None
    live_work: Callable[[list[str], list[str]], list[str]] | None = None

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/v2/session":
                self.send_error(404)
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append(payload)
            method = payload["method"]
            if method == "live_test_inputs" and live_inputs is not None:
                result = live_inputs(payload["params"][1])
            elif method == "live_work" and live_work is not None:
                result = live_work(*payload["params"][1:])
            elif method in {"live_test_inputs", "live_work"}:
                result = []
            else:
                with closing(DB(str(database))) as data:
                    result = getattr(data, method)(*payload["params"])
            body = json.dumps(
                {"jsonrpc": "2.0", "id": payload["id"], "result": result}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        url = f"http://127.0.0.1:{server.server_port}/"

        def run(
            *args,
            lookup: Callable[[list[str]], list[InputRow]] | None = None,
            announce: Callable[[list[str], list[str]], list[str]] | None = None,
        ):
            nonlocal live_inputs, live_work
            live_inputs = lookup
            live_work = announce
            return pytester.runpytest_subprocess(
                "--tmnet",
                "-o",
                f"tmnet_url={url}",
                "-n",
                "2",
                "--dist",
                "loadfile",
                *args,
            )

        try:
            yield run, calls
        finally:
            server.shutdown()
            worker.join()


def test_shared_fixture_coverage_is_not_uploaded_as_test_results(pytester, v2_run):
    pytester.makeconftest(
        """
        import pytest

        @pytest.fixture(scope="session")
        def settings():
            return 1
        """
    )
    pytester.makepyfile(
        test_a="def test_a(settings): assert settings == 1\n",
        test_b="def test_b(settings): assert settings == 1\n",
    )
    run, calls = v2_run

    run().assert_outcomes(passed=2)

    reported = {
        name
        for request in calls
        if request["method"] == "insert_test_file_fps"
        for name in request["params"][0]
    }
    assert reported == {"test_a.py::test_a", "test_b.py::test_b"}


def test_change_to_name_read_by_shared_fixture_runs_its_consumers(pytester, v2_run):
    pytester.makepyfile(settings="LIMIT = 1\n")
    pytester.makeconftest(
        """
        import pytest
        import settings

        @pytest.fixture(scope="session")
        def limit():
            return settings.LIMIT
        """
    )
    pytester.makepyfile(
        test_a="def test_a(limit): assert limit == 1\n",
        test_b="def test_b(limit): assert limit == 1\n",
    )
    run, _ = v2_run
    run().assert_outcomes(passed=2)

    pytester.makepyfile(settings="LIMIT = 22\n")

    run().assert_outcomes(failed=2)


def test_changed_import_time_template_runs_every_test_module_using_helper(
    pytester, v2_run
):
    template = pytester.path / "template.md"
    template.write_text("old")
    pytester.makepyfile(
        helpers="""
        from pathlib import Path
        text = Path(__file__).with_name("template.md").read_text()
        """,
        facade="import helpers\ntext = helpers.text\n",
        test_a="import helpers\ndef test_a(): assert helpers.text == 'old'\n",
        test_b="import facade\ndef test_b(): assert facade.text == 'old'\n",
    )
    run, calls = v2_run
    run().assert_outcomes(passed=2)

    template_readers = {
        name
        for request in calls
        if request["method"] == "insert_test_file_fps"
        for name, outcome in request["params"][0].items()
        if any(dep["filename"].endswith(":template.md") for dep in outcome["deps"])
    }
    assert template_readers == {"test_a.py::test_a", "test_b.py::test_b"}
    template.write_text("new")

    run().assert_outcomes(failed=2)


def test_fixture_pass_remains_reusable_when_next_parameter_skips_setup(
    pytester, v2_run
):
    pytester.makepyfile(
        test_sample="""
        import pytest

        @pytest.fixture(scope="module", params=["a", "b"])
        def shared(request):
            if request.param == "b":
                pytest.skip("second setup skipped")
            return request.param

        def test_one(shared):
            assert shared == "a"

        def test_two(shared):
            assert shared == "a"
        """
    )
    run, calls = v2_run
    run().assert_outcomes(passed=2, skipped=2)

    reusable = {
        name
        for request in calls
        if request["method"] == "insert_test_file_fps"
        for name, record in request["params"][0].items()
        if record.get("completed") and not record.get("failed")
    }
    assert reusable == {"test_sample.py::test_one[a]", "test_sample.py::test_two[a]"}
    repeat = run()
    assert repeat.ret == pytest.ExitCode.OK
    assert repeat.parseoutcomes().get("passed", 0) == 0


def test_unchanged_discovery_is_reused_and_new_tests_are_found(pytester, v2_run):
    run, calls = v2_run
    marker = pytester.path.parent / (pytester.path.name + ".discovered")
    source = f"""
with open({str(marker)!r}, "a") as record:
    record.write("collected\\n")
def test_first(): pass
"""
    pytester.makepyfile(test_known=source)
    run().assert_outcomes(passed=1)
    assert sum(call["method"] == "all_test_executions" for call in calls) == 1
    assert marker.read_text().splitlines() == ["collected"]
    run().assert_outcomes(passed=0)
    assert marker.read_text().splitlines() == ["collected"]
    pytester.makepyfile(test_known=source + "\ndef test_new(): assert False\n")
    run().assert_outcomes(failed=1)
    assert marker.read_text().splitlines() == ["collected", "collected"]


def test_discovery_input_change_exposes_an_added_parameter(pytester, v2_run):
    counts = pytester.path / "count.txt"
    counts.write_text("1")
    pytester.makepyfile(
        test_dynamic="""
        import pytest
        from pathlib import Path

        @pytest.mark.parametrize("n", range(int(Path("count.txt").read_text())))
        def test_value(n):
            assert n == 0
        """
    )
    run, _ = v2_run

    run().assert_outcomes(passed=1)
    run().assert_outcomes(passed=0)
    counts.write_text("2")
    run().assert_outcomes(passed=1, failed=1)


def test_worker_releases_sent_coverage_even_if_pytest_keeps_the_report(
    pytester, v2_run
):
    pytester.makeconftest("""
        from pathlib import Path
        import pytest

        retained = []

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_logreport(report):
            yield
            if report.when in ("setup", "call", "teardown"):
                retained.append(report)

        def pytest_sessionfinish(session):
            if retained:
                fields = ("nodes_files_lines", "nodes_imports", "module_index", "testmon_teardowns",
                          "testmon_required_fixtures", "testmon_closed_fixtures")
                pending = [key for report in retained for key in fields if getattr(report, key, None)]
                owner = "worker" if hasattr(session.config, "workerinput") else "controller"
                Path(owner + ".txt").write_text(",".join(pending))
        """)
    pytester.makepyfile(
        test_a="""
        import pytest

        @pytest.fixture(scope="session")
        def value():
            return 42

        def test_value(value):
            assert value == 42
    """
    )
    run, calls = v2_run
    result = run()
    result.assert_outcomes(passed=1)
    for owner in ("worker", "controller"):
        assert (pytester.path / f"{owner}.txt").read_text() == ""
    assert any(
        record.get("completed")
        for call in calls
        if call["method"] == "insert_test_file_fps"
        for record in call["params"][0].values()
    )


def test_installed_package_changes_collection_in_conftest(
    pytester, monkeypatch, tmp_path_factory, v2_run
):
    site = tmp_path_factory.mktemp("collection-site-packages")
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    package = site / "collected_cases.py"
    package.write_text("CASES = [0]\n")
    pytester.makeconftest("""
        from collected_cases import CASES

        def pytest_generate_tests(metafunc):
            metafunc.parametrize("n", CASES)
    """)
    pytester.makepyfile(test_numbers="def test_n(n): assert n == 0")
    run, _ = v2_run
    run().assert_outcomes(passed=1)
    package.write_text("CASES = [0, 1]\n")
    run().assert_outcomes(failed=1, passed=1)
