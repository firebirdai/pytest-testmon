"""Grade ordinary API 1.2 pytest and 16-worker xdist against a native receiver."""

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory

from testmon.plan import Plan
from testmon.run_api import RunAPI
from testmon.http import ApiSession

TEST = """from pathlib import Path


def test_choice():
    if Path("guard.txt").read_text().strip() == "B":
        assert int(Path("B.txt").read_text()) > 0
    else:
        assert int(Path("A.txt").read_text()) > 0
"""

XTEST = """from pathlib import Path
import pytest


@pytest.fixture(scope="module", autouse=True)
def shared_cleanup():
    yield
    if Path("cleanup.txt").read_text().strip() == "fail":
        raise ValueError("real shared fixture cleanup failure")


def test_earlier_body():
    assert int(Path("A.txt").read_text()) > 0


def test_last_body():
    assert int(Path("B.txt").read_text()) > 0
"""


def results(session, run, input_root, output):
    api = RunAPI(session, run)
    plan = Plan(input_root)
    plan.refresh(api)
    observations = {}
    for line in output.splitlines():
        marker = "Testmon observation receipt "
        if marker in line:
            observation = json.loads(line.partition(marker)[2])
            observations[(observation["case"], observation["phase"])] = (
                observation["question"],
                observation["outcome"],
            )
        marker = "Testmon aggregate goal "
        if marker in line:
            goal = json.loads(line.partition(marker)[2])
            fragment = plan.fragments.get(goal["question"])
            if fragment is not None:
                observations[(goal["case"], "aggregate")] = (
                    goal["question"],
                    fragment["state"],
                )
    return plan, observations


def open_input(session, run):
    reply = RunAPI(session, run).plan()
    return reply["input"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Native API 1.2 service base URL")
    parser.add_argument("--api-key-file", type=Path, required=True)
    parser.add_argument(
        "--serial-only", action="store_true", help="Skip the repeated 16-worker control"
    )
    parser.add_argument(
        "--mixed-only",
        action="store_true",
        help="Exercise partial reuse on a real -n1 worker",
    )
    parser.add_argument(
        "--config-only",
        action="store_true",
        help="Test the effective pytest configuration projection",
    )
    parser.add_argument(
        "--shard-scheduling-only",
        action="store_true",
        help="Verify physical file affinity and worker trimming through native pytest -n16",
    )
    options = parser.parse_args()
    key = options.api_key_file.read_text().strip()
    reactor = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="testmon-api12-grade-") as temporary:
        temp = Path(temporary)
        project = temp / "checkout"
        project.mkdir()
        (project / ".gitignore").write_text(".venv/\n.pytest_cache/\n__pycache__/\n")
        venv = project / ".venv"
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", str(venv)], check=True
        )
        installed = Path(sysconfig.get_path("purelib"))
        site_packages = next(venv.glob("lib/python*/site-packages"))
        site_packages.rmdir()
        site_packages.symlink_to(installed, target_is_directory=True)
        python = venv / "bin/python"
        (project / "pytest.ini").write_text(f"[pytest]\ntmnet_url = {options.url}\n")
        (project / "test_choice.py").write_text(TEST)
        (project / "test_fixture.py").write_text(XTEST)
        (project / "guard.txt").write_text("A")
        (project / "A.txt").write_text("1")
        (project / "B.txt").write_text("2")
        (project / "cleanup.txt").write_text("pass")
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        subprocess.run(["git", "add", "."], cwd=project, check=True)
        session = ApiSession(options.url, key, 5)
        imports = temp / "imports.txt"
        cases = {}
        requests = []
        index = 0
        try:

            def run(guard, a, b, cleanup, *arguments, exitcode=0, explicit=True):
                for name, value in {
                    "guard": guard,
                    "A": a,
                    "B": b,
                    "cleanup": cleanup,
                    "unrelated": index,
                }.items():
                    (project / f"{name}.txt").write_text(str(value))
                (temp / "testmon.log").unlink(missing_ok=True)
                child = subprocess.run(
                    [
                        str(python),
                        "-m",
                        "pytest",
                        "--tmnet",
                        *(("--tmnet-transport=v2",) if explicit else ()),
                        "-q",
                        # Upload threads log receipts; live logging would lose some.
                        f"--log-file={temp / 'testmon.log'}",
                        "--log-file-level=DEBUG",
                        # Every xdist worker opens it too, and must not empty it.
                        "--log-file-mode=a",
                        *arguments,
                    ],
                    cwd=project,
                    text=True,
                    capture_output=True,
                    env={
                        **os.environ,
                        "TMNET_API_KEY": key,
                        "PYTHONPATH": str(reactor),
                    },
                )
                logged = (temp / "testmon.log").read_text()
                output = child.stdout + child.stderr + logged
                if child.returncode != exitcode:
                    raise AssertionError(output)
                match = re.search(r"Testmon run ([0-9a-f-]{36})", output)
                if match is None:
                    raise AssertionError("ordinary pytest did not open an API 1.2 run")
                run_id = match[1]
                for line in logged.splitlines():
                    prefix = "Testmon graph HTTP totals before completion: "
                    if prefix in line:
                        requests.append(
                            {
                                "run": run_id,
                                "targets": arguments,
                                **ast.literal_eval(line.partition(prefix)[2]),
                            }
                        )
                return run_id, open_input(session, run_id), output

            if options.shard_scheduling_only:
                directory = project / "shards"
                directory.mkdir()
                physical = temp / "shard-markers.jsonl"
                direct = "test_explicit.py"
                files = [f"shards/test_file_{index:02}.py" for index in range(15)]
                for index, filename in enumerate([*files, direct]):
                    for letter in ("a", "b"):
                        (project / f"signal-{index}-{letter}.txt").write_text("1")
                    (project / filename).write_text(f"""import json
import os
from pathlib import Path
import pytest

def record(phase):
    with open({str(physical)!r}, 'a', encoding='utf-8') as marker:
        marker.write(json.dumps([{filename!r}, os.environ["PYTEST_XDIST_WORKER"], phase]) + '\\n')

record("import")

@pytest.fixture(scope="module", autouse=True)
def shared():
    record("setup")
    yield
    record("cleanup")

def test_a():
    record("a")
    assert int(Path("signal-{index}-a.txt").read_text()) > 0

def test_b():
    record("b")
    assert int(Path("signal-{index}-b.txt").read_text()) > 0
""")
                subprocess.run(["git", "add", "."], cwd=project, check=True)

                def events():
                    return [
                        json.loads(row) for row in physical.read_text().splitlines()
                    ]

                def assert_only(path, phases):
                    observed = events()
                    assert {item[0] for item in observed} == {path}, observed
                    assert len({item[1] for item in observed}) == 1, observed
                    assert [item[2] for item in observed] == phases, observed
                    return observed

                worker_args = ("-n16", "--dist=loadfile")
                cold = run("A", 1, 2, "pass", *worker_args, "shards", direct)
                cold_events = events()
                assert {item[0] for item in cold_events} == set([*files, direct]), (
                    cold_events
                )
                assert len({item[1] for item in cold_events}) == 16, cold_events
                for path in [*files, direct]:
                    file_events = [event for event in cold_events if event[0] == path]
                    assert len({item[1] for item in file_events}) == 1, file_events
                    assert [item[2] for item in file_events] == [
                        "import",
                        "setup",
                        "a",
                        "b",
                        "cleanup",
                    ], file_events

                physical.write_text("")
                (project / "signal-15-b.txt").write_text("2")
                mixed = run("A", 1, 2, "pass", *worker_args, "shards", direct)
                mixed_events = assert_only(direct, ["import", "setup", "b", "cleanup"])

                physical.write_text("")
                (project / "signal-0-b.txt").write_text("2")
                directory_run = run("A", 1, 2, "pass", *worker_args, "shards")
                directory_events = assert_only(
                    files[0], ["import", "setup", "b", "cleanup"]
                )

                physical.write_text("")
                (project / "signal-15-a.txt").write_text("2")
                specific = run(
                    "A",
                    1,
                    2,
                    "pass",
                    *worker_args,
                    "--testmon-forceselect",
                    direct + "::test_a",
                )
                selected_events = assert_only(
                    direct, ["import", "setup", "a", "cleanup"]
                )

                for execution, counts in zip(
                    (cold, mixed, directory_run, specific),
                    ((32, 32, 0, 0), (2, 1, 1, 30), (2, 1, 1, 28), (1, 1, 0, 0)),
                    strict=True,
                ):
                    collected, selected, reused, prepruned = counts
                    output = execution[2]
                    assert (
                        f"Testmon collection: collected={collected} selected={selected} "
                        f"reused={reused} prepruned={prepruned}" in output
                    ), output
                    percentages = re.findall(r"\[\s*(\d+)%\]", output)
                    assert percentages and max(map(int, percentages)) == 100, output

                for execution in (mixed, directory_run, specific):
                    assert (
                        "Testmon scheduled 1 of 16 workers for 1 pending files"
                        in execution[2]
                    )
                    assert re.search(
                        r"^1 worker \[\d+ items?\]$", execution[2], re.MULTILINE
                    ), execution[2]
                print(
                    json.dumps(
                        {
                            "cold_run": cold[0],
                            "cold_workers": len({item[1] for item in cold_events}),
                            "cold_imports": sum(
                                item[2] == "import" for item in cold_events
                            ),
                            "warm_mixed": {"run": mixed[0], "markers": mixed_events},
                            "warm_directory": {
                                "run": directory_run[0],
                                "markers": directory_events,
                            },
                            "single_test_id": {
                                "run": specific[0],
                                "markers": selected_events,
                            },
                            "http": requests,
                        },
                        indent=2,
                    )
                )
                return

            if options.config_only:
                (project / "pytest.ini").unlink()
                ini = project / "pyproject.toml"
                effective = temp / "effective-consumer.txt"
                raw = temp / "raw-consumer.txt"
                (project / "test_effective.py").write_text(f"""def test_effective():
    with open({str(effective)!r}, "a", encoding="utf-8") as output:
        output.write("executed\\n")
""")
                (project / "test_raw.py").write_text(f"""from pathlib import Path


def test_raw():
    assert "[tool.unrelated]" in Path("pyproject.toml").read_text()
    with open({str(raw)!r}, "a", encoding="utf-8") as output:
        output.write("executed\\n")
""")

                def configure(sibling, patterns):
                    ini.write_text(
                        "[tool.pytest.ini_options]\n"
                        f'tmnet_url = "{options.url}"\n'
                        f"python_functions = {json.dumps(patterns)}\n"
                        "[tool.unrelated]\n"
                        f'ignore = ["{sibling}"]\n'
                    )

                configure("a", ["test_*"])
                run(
                    "A",
                    1,
                    2,
                    "pass",
                    "test_effective.py",
                    "test_raw.py",
                    explicit=False,
                )
                configure("b", ["test_*"])
                run("A", 1, 2, "pass", "test_effective.py", "test_raw.py")
                assert effective.read_text().splitlines() == ["executed"]
                assert raw.read_text().splitlines() == ["executed", "executed"]
                configure("b", ["test_*", "check_*"])
                run("A", 1, 2, "pass", "test_effective.py", "test_raw.py")
                assert effective.read_text().splitlines() == ["executed"] * 2
                assert raw.read_text().splitlines() == ["executed"] * 3
                print(
                    json.dumps(
                        {
                            "effective_executions": 2,
                            "raw_executions": 3,
                            "http": requests,
                        },
                        indent=2,
                    )
                )
                return

            if options.mixed_only:
                marker = temp / "mixed-execution.txt"
                (project / "test_mixed.py").write_text(f"""from pathlib import Path
import pytest

def record(step):
    with open({str(marker)!r}, "a", encoding="utf-8") as output:
        output.write(step + "\\n")

record("import")

@pytest.fixture(scope="module", autouse=True)
def shared():
    record("setup")
    yield
    record("cleanup")

def test_a():
    record("A")
    assert int(Path("A.txt").read_text()) > 0

def test_b():
    record("B")
    assert int(Path("B.txt").read_text()) > 0
""")
                run("A", 1, 2, "pass", "-n1", "--dist=loadfile", "test_mixed.py")
                run("A", 1, 3, "pass", "-n1", "--dist=loadfile", "test_mixed.py")
                actual = marker.read_text().splitlines()
                assert (
                    actual == "import setup A B cleanup import setup B cleanup".split()
                ), actual
                print(
                    json.dumps(
                        {"actual_worker_execution": actual, "http": requests}, indent=2
                    )
                )
                return

            first = run("A", 1, 2, "pass", "test_choice.py", explicit=False)
            branch = run("B", 1, 2, "pass", "test_choice.py")
            changed = run("B", 1, 3, "pass", "test_choice.py")
            ignored = run("B", 99, 3, "pass", "test_choice.py")
            serial = [
                results(session, *execution)[1][("test_choice.py::test_choice", "body")]
                for execution in (first, branch, changed)
            ]
            assert all(outcome == "pass" for _, outcome in serial)
            assert serial[0][0] != serial[1][0] != serial[2][0]
            warm_plan, warm_executed = results(session, *ignored)
            assert warm_plan.fragments[serial[2][0]]["state"] == "satisfied"
            assert ("test_choice.py::test_choice", "body") not in warm_executed
            serial.append(serial[-1])

            empty = project / "empty_case"
            empty.mkdir()
            empty_imports = temp / "empty-imports.txt"
            (empty / "test_empty.py").write_text(
                f"with open({str(empty_imports)!r}, 'a', encoding='utf-8') as output:\n"
                "    output.write('imported\\n')\n"
            )
            run("A", 1, 2, "pass", "empty_case", exitcode=5)
            run("A", 1, 2, "pass", "empty_case", exitcode=5)
            # A file without tests is imported again, so pytest can say there is none.
            assert empty_imports.read_text().splitlines() == ["imported"] * 2

            reuse = project / "reuse_case"
            reuse.mkdir()
            events = temp / "reuse-events.txt"
            reusable_source = reuse / "test_resource.py"
            reusable_source.write_text(f"""import pytest


def record(message):
    with open({str(events)!r}, "a", encoding="utf-8") as output:
        output.write(message + "\\n")


record("import")


@pytest.fixture(scope="module")
def resource():
    record("setup")
    yield 1
    record("cleanup")


def test_demanded_body(resource):
    record("body")
    assert resource == 1
""")
            retention = run("A", 1, 2, "pass", "reuse_case")
            (project / "docs-only.md").write_text("An unrelated checkout edit")
            warm = run("A", 1, 2, "pass", "reuse_case")
            assert retention[1] != warm[1]
            assert events.read_text().splitlines() == [
                "import",
                "setup",
                "body",
                "cleanup",
            ]
            reusable_source.write_text(
                reusable_source.read_text().replace(
                    "assert resource == 1", "assert resource + 1 == 2"
                )
            )
            run("A", 1, 2, "pass", "reuse_case")
            assert (
                events.read_text().splitlines()
                == ["import", "setup", "body", "cleanup"] * 2
            )

            if options.serial_only:
                print(
                    json.dumps(
                        {
                            "branch_questions": serial,
                            "nonempty_fixture_events": events.read_text().splitlines(),
                            "warm_empty_imports": len(
                                empty_imports.read_text().splitlines()
                            ),
                            "http": requests,
                        },
                        indent=2,
                    )
                )
                return

            suite = project / "suite"
            suite.mkdir()
            for index in range(16):
                path = f"suite/test_worker_{index:04d}.py"
                (project / path).write_text(
                    "import os\n"
                    f"with open({str(imports)!r}, 'a', encoding='utf-8') as log:\n"
                    "    log.write(os.environ['PYTEST_XDIST_WORKER'] + ':' + __file__ + '\\n')\n"
                    "\ndef test_body():\n    assert 2 + 2 == 4\n"
                )
            (suite / "test_cleanup.py").write_text(XTEST)
            run_id, input_root, output = run(
                "B", 1, 2, "fail", "-n", "16", "--dist=loadfile", "suite", exitcode=1
            )
            imported = imports.read_text().splitlines()
            # As in stock xdist, every worker collects every file it may run.
            assert len(set(imported)) == len(imported) == 16 * 16
            assert len({line.partition(":")[0] for line in imported}) == 16
            _, phase_rows = results(session, run_id, input_root, output)
            assert (
                phase_rows[("suite/test_cleanup.py::test_earlier_body", "body")][1]
                == "pass"
            )
            assert (
                phase_rows[("suite/test_cleanup.py::test_last_body", "cleanup")][1]
                == "fail"
            )
            print(
                json.dumps(
                    {
                        "branch_questions": serial,
                        "http": requests,
                        "xdist_run": run_id,
                        "imported_files": len(imported),
                        "nonempty_fixture_events": events.read_text().splitlines(),
                        "warm_empty_imports": len(
                            empty_imports.read_text().splitlines()
                        ),
                        "distinct_workers": len(
                            {line.partition(":")[0] for line in imported}
                        ),
                        "pytest_aggregate_failed": "real shared fixture cleanup failure"
                        in output,
                        "receipt": {
                            f"{case} {phase}": answer
                            for (case, phase), answer in phase_rows.items()
                            if case and case.startswith("suite/test_cleanup.py")
                        },
                    },
                    indent=2,
                )
            )
        finally:
            session.close()


if __name__ == "__main__":
    main()
