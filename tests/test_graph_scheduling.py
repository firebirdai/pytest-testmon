"""Workers stay loaded, reuse carries across runs, and the counts shown are true."""

import ast
import math
from collections import Counter
from xml.etree import ElementTree

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

WORKERS = 16
NAP = 0.2


def timed_file(marker, count):
    return f"""
        import os
        import time

        import pytest

        @pytest.mark.parametrize("index", range({count}))
        def test_nap(index):
            started = time.time()
            time.sleep({NAP})
            with open({str(marker)!r}, "a") as output:
                worker = os.environ.get("PYTEST_XDIST_WORKER")
                output.write(f"{{worker}},{{started}},{{time.time()}},{{os.path.basename(__file__)}}\\n")
        """


def spans_of(project, *arguments):
    """Which worker ran each test of fifteen small files and one large one."""
    spans = project.marker.with_suffix(".spans")
    for index in range(WORKERS - 1):
        project.write(f"tests/test_{index:02}.py", timed_file(spans, 10))
    project.write("tests/test_large.py", timed_file(spans, 100))

    project.run("-n", str(WORKERS), *arguments, "tests")

    return [line.split(",") for line in spans.read_text().splitlines()]


def test_a_large_file_does_not_leave_workers_idle(project):
    rows = spans_of(project, "--dist=load")

    ran = Counter(worker for worker, *_ in rows)
    assert len(rows) == 250
    assert len(ran) == WORKERS
    assert max(ran.values()) <= 2 * math.ceil(250 / WORKERS)


def test_loadfile_keeps_each_file_on_one_worker_and_still_balances(project):
    rows = spans_of(project, "--dist=loadfile")

    assert len(rows) == 250
    by_file = {}
    for worker, _, _, name in rows:
        by_file.setdefault(name, set()).add(worker)
    assert all(len(workers) == 1 for workers in by_file.values())
    # The large file fills one worker; the other fifteen share the small files.
    large = next(w for name, (w,) in by_file.items() if name == "test_large.py")
    ran = Counter(worker for worker, *_ in rows if worker != large)
    assert len(ran) == WORKERS - 1
    assert max(ran.values()) <= 2 * math.ceil(150 / (WORKERS - 1))


def three_files(project):
    for name in "abc":
        project.write(
            f"test_{name}.py",
            """
            def test_one():
                record()

            def test_two():
                record()
            """,
        )


@pytest.mark.parametrize("arguments", [(), ("-n", "2"), ("-n", "2", "--dist=loadfile")])
def test_each_run_states_what_it_selected_and_why(project, arguments):
    three_files(project)

    def said(line):
        return any(found.startswith(line) for found in project.output)

    assert project.run(*arguments) == (0, 6)
    assert said(
        "TestTorrent: 6 tests, 6 selected to run, 0 reused; "
        "no applicable evidence for 3 of 3 files"
    )

    assert project.run(*arguments) == (0, 0)
    assert said("TestTorrent: 0 tests selected to run; everything is reused, 3 files")

    project.edit("test_b.py", "def test_two", "def test_renamed")
    assert project.run(*arguments) == (0, 2)
    assert said(
        "TestTorrent: 6 tests, 2 selected to run, 4 reused; "
        "no applicable evidence for 1 of 3 files"
    )
    if arguments:
        # Two tests of test_b, and one item for each file left unread.
        assert any("2 workers [4 items]" in line for line in project.output)


def test_no_run_deletes_recorded_evidence(project):
    project.write(
        "conftest.py",
        """
        from testmon.db import DB

        def refuse(*arguments, **keywords):
            raise AssertionError("the graph path deleted test executions")

        DB.delete_test_executions = refuse
        """,
    )
    three_files(project)

    assert project.run("-n", "2") == (0, 6)
    assert project.run("-n", "2", "test_a.py") == (0, 0)
    assert project.run("-n", "2") == (0, 0)
    assert not list(project.root.glob(".testmondata*"))


def test_results_are_uploaded_in_batches_while_tests_run(project):
    project.write(
        "test_slow.py",
        """
        import time

        import pytest

        @pytest.mark.parametrize("index", range(100))
        def test_nap(index):
            record()
            time.sleep(0.03)
        """,
    )

    assert project.run("-n", "2") == (0, 100)

    totals = next(line for line in project.output if "HTTP totals" in line)
    counts = ast.literal_eval(totals.split("before completion: ")[1])["counts"]
    # 301 results: requests carry many of them, not one per test.
    assert counts["observations"] <= 30
    assert counts["exchange"] <= 60


def test_results_of_tests_that_ran_ahead_of_their_lease_are_published(project):
    if not project.service:
        pytest.skip("needs a service whose leases can be slowed")
    for name in ("a", "b", "c"):
        project.write(
            f"test_{name}.py",
            "def test_0():\n    record()\n"
            + "".join(f"def test_{i}():\n    record()\n" for i in range(1, 100)),
        )
    project.service.lease_delay = 0.5

    assert project.run("-n", str(WORKERS)) == (0, 300)
    project.service.lease_delay = 0

    # Another file-level run finds every answer, so none was dropped.
    assert project.run("-n", str(WORKERS)) == (0, 0)
    assert any("everything is reused, 3 files" in line for line in project.output)


def test_results_that_ran_ahead_keep_what_they_consumed(project):
    project.write("helper.py", "def limit():\n    return 1\n")
    for name in ("a", "b", "c"):
        project.write(
            f"test_{name}.py",
            "from helper import limit\n"
            + "".join(
                f"def test_{i}():\n    record()\n    assert limit()\n"
                for i in range(100)
            ),
        )
    # A real service is slow enough for tests to run ahead; the stand-in is slowed.
    if project.service:
        project.service.lease_delay = 0.5
    assert project.run("-n", str(WORKERS)) == (0, 300)

    if project.service:
        project.service.lease_delay = 0
    assert project.run("-n", str(WORKERS)) == (0, 0)
    project.edit("helper.py", "return 1", "return 0")

    assert project.run("-n", str(WORKERS)) == (1, 300)


def test_a_report_without_its_observation_is_never_a_pass(project):
    project.write(
        "conftest.py",
        """
        import pytest

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_logreport(report):
            report.__dict__.pop("testmon_api12_inputs", None)
            yield
        """,
    )
    project.write("test_a.py", "def test_0():\n    record()\n")

    # Unobserved is inconclusive: the run is not accepted, so not a pass.
    assert project.run() == (1, 1)
    assert project.run() == (1, 1)


def fixture_events(project, dist):
    """Two modules of 60 function tests and 60 method tests behind one fixture."""
    events = project.root.parent / "fixtures.txt"
    module = f"""
    import os
    import time
    import pytest

    def note(*words):
        with open({str(events)!r}, "a") as file:
            file.write(" ".join((os.environ["PYTEST_XDIST_WORKER"], __name__, *words)) + "\\n")

    @pytest.fixture(scope="module")
    def resource():
        token = str(time.monotonic_ns())
        note("setup", token)
        yield token
        note("teardown", token)
    """
    tests = "".join(
        f"\n    def test_{i}(resource):\n        note('use', resource)\n        time.sleep(0.005)\n"
        for i in range(60)
    )
    methods = "\n    class TestMethods:\n" + "".join(
        f"\n        def test_{i}(self, resource):\n            note('method', resource)\n            time.sleep(0.005)\n"
        for i in range(60)
    )
    for name in ("a", "b"):
        project.write(f"test_{name}.py", module + tests + methods)

    code, _ = project.run("-n", "4", "--dist", dist)

    assert code == 0
    live, setups, used, workers = {}, Counter(), Counter(), {}
    for line in events.read_text().splitlines():
        worker, name, word, token = line.split()
        if word == "setup":
            assert (worker, name) not in live
            live[worker, name] = token
            setups[name] += 1
        elif word == "teardown":
            assert live.pop((worker, name)) == token
        else:
            assert live[worker, name] == token
            used[name] += 1
            workers.setdefault((name, word), set()).add(worker)
    assert not live
    assert used == {"test_a": 120, "test_b": 120}
    return setups, workers


def test_loadfile_sets_a_module_fixture_up_once_per_file(project):
    setups, workers = fixture_events(project, "loadfile")

    assert setups == {"test_a": 1, "test_b": 1}
    assert workers["test_a", "use"] == workers["test_a", "method"]


def test_loadscope_keeps_each_module_and_class_on_one_worker(project):
    _, workers = fixture_events(project, "loadscope")

    assert all(len(found) == 1 for found in workers.values())


@pytest.mark.parametrize("dist", ["loadfile", "loadscope", "loadgroup"])
def test_units_of_one_test_do_not_leave_a_worker_waiting(project, dist):
    # A worker holds a test until it knows what follows, so one is never enough.
    for name in "abc":
        project.write(f"test_{name}.py", "def test_only():\n    record()\n")

    arguments = ("-n", "1", "--dist", dist, "-o", "faulthandler_timeout=20")
    assert project.run(*arguments, timeout=60) == (0, 3)


def test_load_sets_a_module_fixture_up_on_every_worker_that_uses_it(project):
    fixture_events(project, "load")


def test_loadgroup_keeps_each_group_on_one_worker(project):
    events = project.root.parent / "groups.txt"
    for name in ("a", "b"):
        project.write(
            f"test_{name}.py",
            f"""
            import os
            import pytest

            @pytest.mark.parametrize("index", range(60))
            @pytest.mark.xdist_group("shared")
            def test_grouped(index):
                with open({str(events)!r}, "a") as file:
                    file.write(os.environ["PYTEST_XDIST_WORKER"] + "\\n")
                record()

            @pytest.mark.parametrize("index", range(60))
            def test_loose(index):
                record()
            """,
        )

    assert project.run("-n", "4", "--dist", "loadgroup") == (0, 240)

    lines = events.read_text().split()
    assert len(lines) == 120
    assert len(set(lines)) == 1


def test_each_is_refused_with_the_reason(project):
    project.write("test_a.py", "def test_one():\n    record()\n")

    code, ran = project.run("-n", "2", "--dist", "each")

    assert (code, ran) == (pytest.ExitCode.USAGE_ERROR, 0)
    assert any(
        "every worker runs every test" in line
        for line in project.output + project.errors
    )


REUSED = "reused by TestTorrent: a recorded pass applies to the current inputs"
ALL_REUSED = "TestTorrent: 0 tests selected to run; everything is reused, 30 files"


@pytest.mark.parametrize("arguments", [(), ("-n", "4")], ids=["serial", "xdist"])
def test_an_unchanged_run_reads_only_the_plan_summary(project, arguments):
    for number in range(30):
        project.write(
            f"test_{number:02}.py",
            "".join(f"def test_{i}():\n    record()\n" for i in range(20)),
        )
    assert project.run(*arguments) == (0, 600)

    assert project.run(*arguments) == (0, 0)

    assert any(line.startswith(ALL_REUSED) for line in project.output)
    totals = next(line for line in project.output if "HTTP totals" in line)
    wire = ast.literal_eval(totals.split("before completion: ")[1])
    assert wire["counts"] == {"version": 1, "open_run": 1, "exchange": 1, "plan": 1}


def test_an_unchanged_run_the_service_will_not_complete_runs_everything(project):
    if not project.service:
        pytest.skip("needs a service that can be told to refuse completion")
    three_files(project)
    assert project.run("-n", "2") == (0, 6)
    project.service.refuses_completion = True

    # Everything runs after all, and a run that stays refused does not pass.
    assert project.run("-n", "2") == (1, 6)


@pytest.mark.parametrize("arguments", [(), ("-n", "4")], ids=["serial", "xdist"])
def test_a_reused_test_is_reported_as_skipped_with_the_reason(project, arguments):
    three_files(project)
    # Both runs need the same options: they are part of what is being answered.
    arguments = (*arguments, "-rs", "--junitxml=../junit.xml", "--testmon-list-reused")
    assert project.run(*arguments) == (0, 6)
    project.edit(
        "test_b.py", "def test_one():\n    record()", "def test_one():\n    record(); 1"
    )

    # test_b is imported for its changed test; the two unchanged files are not,
    # and their four tests are reported all the same.
    assert project.run(*arguments) == (0, 1)

    assert any("1 passed, 5 skipped" in line for line in project.output)
    assert any("reused by TestTorrent" in line for line in project.output)
    cases = ElementTree.parse(project.root.parent / "junit.xml").iter("testcase")
    skipped = [case.find("skipped") is not None for case in cases]
    assert sorted(skipped) == [False] + [True] * 5


def test_the_printed_seed_repeats_the_file_order(project, monkeypatch):
    for number in range(8):
        project.write(
            f"test_{number}.py",
            "def test_one():\n"
            f"    open({str(project.marker)!r}, 'a').write(__name__ + '\\n')\n",
        )

    def order(*arguments):
        project.marker.write_text("")
        project.run("-n", "1", "--testmon-noselect", *arguments)
        return project.marker.read_text().split()

    first = order("--testmon-order-seed=7")

    assert order("--testmon-order-seed=7") == first
    assert any("; order seed 7" in line for line in project.output)
    assert any(order(f"--testmon-order-seed={seed}") != first for seed in (8, 9, 10))
    monkeypatch.setenv("TESTMON_ORDER_SEED", "7")
    assert order() == first


def listed(path):
    """Each JUnit testcase and, when it was skipped, the reason."""
    return Counter(
        (
            case.get("classname"),
            case.get("name"),
            "".join(skip.get("message") for skip in case.iter("skipped")),
        )
        for case in ElementTree.parse(path).iter("testcase")
    )


def four_of_each_kind(project):
    """Three files of four tests, each noting its import."""
    imports = project.marker.with_suffix(".imports")
    for name in "abc":
        project.write(
            f"test_{name}.py",
            f"""
            import pytest

            with open({str(imports)!r}, "a") as output:
                output.write("{name}\\n")

            def test_plain():
                record()

            @pytest.mark.parametrize("value", ["x", "y z"])
            def test_param(value):
                record()

            class TestGroup:
                def test_method(self):
                    record()
            """,
        )
    return imports


@pytest.mark.parametrize("arguments", [(), ("-n", "2")], ids=["serial", "xdist"])
def test_the_list_option_reports_each_test_of_an_unimported_file(project, arguments):
    imports = four_of_each_kind(project)
    junit = project.root.parent / "junit.xml"
    arguments = (*arguments, "--junitxml=../junit.xml")
    assert project.run(*arguments) == (0, 12)
    cold = listed(junit)
    imports.unlink()

    assert project.run(*arguments, "--testmon-list-reused") == (0, 0)

    assert not imports.exists()
    assert listed(junit) == Counter(
        (classname, name, REUSED) for classname, name, _ in cold
    )
    assert any("12 skipped" in line for line in project.output)


def test_doctest_collection_still_imports_and_reports_each_test_once(project):
    four_of_each_kind(project)
    junit = project.root.parent / "junit.xml"
    arguments = ("--doctest-modules", "--junitxml=../junit.xml")
    assert project.run(*arguments) == (0, 12)

    assert project.run(*arguments) == (0, 0)

    assert sum(listed(junit).values()) == 12


FILE_REUSED = "reused by TestTorrent: every test in this file has a recorded pass"


def wire_counts(project):
    totals = next(line for line in project.output if "HTTP totals" in line)
    return ast.literal_eval(totals.split("before completion: ")[1])["counts"]


@pytest.mark.parametrize("arguments", [(), ("-n", "2")], ids=["serial", "xdist"])
def test_an_unchanged_run_names_each_reused_file_and_reads_no_manifest(
    project, arguments
):
    imports = four_of_each_kind(project)
    junit = project.root.parent / "junit.xml"
    arguments = (*arguments, "-v", "--junitxml=../junit.xml")
    assert project.run(*arguments) == (0, 12)
    imports.unlink()

    assert project.run(*arguments) == (0, 0)

    assert not imports.exists()
    assert wire_counts(project) == {
        "version": 1,
        "open_run": 1,
        "exchange": 1,
        "plan": 1,
    }
    assert listed(junit) == Counter(
        (f"test_{name}", f"test_{name}.py", FILE_REUSED) for name in "abc"
    )
    assert any("everything is reused, 3 files" in line for line in project.output)
    assert "  test_b.py: reused" in project.output


def test_a_partly_reused_run_counts_the_tests_of_each_unimported_file(project):
    imports = four_of_each_kind(project)
    junit = project.root.parent / "junit.xml"
    arguments = ("-v", "--junitxml=../junit.xml")
    assert project.run(*arguments) == (0, 12)
    project.edit(
        "test_b.py",
        "def test_plain():\n    record()",
        "def test_plain():\n    record(); 1",
    )
    imports.unlink()

    assert project.run(*arguments) == (0, 4)

    assert imports.read_text().split() == ["b"]
    found = listed(junit)
    assert sum(found.values()) == 6  # test_b's four, and one for each other
    for name in "ac":
        reason = "reused by TestTorrent: every test in this file has a recorded pass"
        assert found[f"test_{name}", f"test_{name}.py", reason] == 1
        assert f"  test_{name}.py: reused" in project.output
    assert any("12 tests, 4 selected to run, 8 reused" in x for x in project.output)


def test_asking_for_the_list_does_not_change_what_is_reused(project, monkeypatch):
    four_of_each_kind(project)
    assert project.run() == (0, 12)
    monkeypatch.setenv("TESTMON_LIST_REUSED", "1")

    assert project.run("--testmon-order-seed=3") == (0, 0)

    assert any("12 tests, 0 selected to run, 12 reused" in x for x in project.output)


def test_tests_the_source_does_not_spell_out_are_still_reused(project):
    project.write(
        "base.py", "class Shared:\n    def test_it(self):\n        record()\n"
    )
    project.write(
        "test_a.py", "from base import Shared\n\nclass TestA(Shared):\n    pass\n"
    )
    project.write("test_b.py", "def test_b():\n    record()\n")
    assert project.run("-rs") == (0, 2)

    assert project.run("-rs") == (0, 0)

    assert any("2 skipped" in line for line in project.output)
