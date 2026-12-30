import json
import sqlite3
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

from testmon.process_code import read_source_sha
from testmon.proof_events import ProofEvents
from tests.test_v2_dependencies import v2_run as v2_run

pytest_plugins = ("pytester",)
sharded_collection = pytest.importorskip("testmon.sharded_collection")


def test_weighted_owners_balance_files_without_splitting_them():
    durations = {
        "test_a.py::test_first": 3,
        "test_a.py::test_second": 2,
        "test_b.py::test_first": 3,
        "test_c.py::test_first": 2,
    }
    assert sharded_collection.weighted_owners(durations, 2) == {
        "test_a.py": 0,
        "test_b.py": 1,
        "test_c.py": 1,
    }
    zero_weights = sharded_collection.weighted_owners(
        {"test_a.py::a": 0, "test_b.py::b": 0}, 2
    )
    assert set(zero_weights.values()) == {
        0,
        1,
    }


@pytest.mark.parametrize("explicit_worker_split", [False, True])
def test_only_proof_files_run_on_the_isolated_worker(
    pytester, monkeypatch, explicit_worker_split
):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    pytester.makeini("[pytest]\ntestpaths = tests")
    directory = pytester.mkdir("tests")
    (directory / "test_proof.py").write_text(
        "def test_proof(isolated_worker): assert isolated_worker\n"
        "def test_same_file(isolated_worker): assert isolated_worker\n"
    )
    (directory / "test_normal.py").write_text(
        "from pathlib import Path\n"
        "from time import monotonic, sleep\n"
        "def test_normal(isolated_worker):\n"
        "    assert not isolated_worker\n"
        "    deadline = monotonic() + 5\n"
        "    while not Path('certified').is_file() and monotonic() < deadline:\n"
        "        sleep(0.01)\n"
        "    assert Path('certified').is_file()\n"
    )
    pytester.makeconftest(
        """
        import sys
        from pathlib import Path
        import pytest

        @pytest.hookimpl(optionalhook=True)
        def pytest_configure_node(node):
            node.workerinput["isolated_fixture"] = node.gateway.spec.python == sys.executable

        @pytest.fixture
        def isolated_worker(request):
            return request.config.workerinput["isolated_fixture"]

        @pytest.fixture(scope="session", autouse=True)
        def session_resource(request):
            yield
            if request.config.workerinput["isolated_fixture"]:
                Path("isolated-session-closed").touch()
        """
    )
    manifest = pytester.path / "proofs.json"
    manifest.write_text(
        json.dumps(
            {
                "tests/test_proof.py::test_proof": {
                    "fact": "tests/test_proof.py::test_proof",
                    "classname": "tests.test_proof",
                    "name": "test_proof",
                    "scope": "local",
                    "recipe": "local",
                    "revision": "fixture",
                    "inputs": [],
                }
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "http://127.0.0.1/v2/proofs")
    monkeypatch.setenv("TMNET_API_KEY", "fixture-only")
    monkeypatch.setenv("TESTMON_V2_PROOF_WORKER", sys.executable)
    contract = pytester.path / "collection.json"
    pytester.runpytest_subprocess(
        "-p",
        "testmon.sharded_collection",
        "--collect-only",
        "--testmon-collection-contract",
        str(contract),
    ).assert_outcomes()

    def call(_events, operation, payload):
        if operation == "plan":
            return [
                {"state": "claimed", "fingerprint": item["fact"]}
                for item in payload["manifests"]
            ]
        assert operation == "certify"
        assert Path("isolated-session-closed").is_file()
        Path("certified").touch()
        return {"state": "certified", "fingerprint": payload["manifest"]["fact"]}

    monkeypatch.setattr(ProofEvents, "call", call)
    workers = (
        ("--tx", "popen", "--tx", f"popen//python={sys.executable}")
        if explicit_worker_split
        else ("-n", "2")
    )
    result = pytester.runpytest_inprocess(
        "-p",
        "xdist",
        "-p",
        "testmon.proof_events",
        "-p",
        "testmon.sharded_collection",
        "--testmon-collection-contract",
        str(contract),
        "--dist",
        "loadfile",
        *workers,
    )
    result.assert_outcomes(passed=3)


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("def test_added(): pass\n", "collection changed"),
        ("", "collection changed"),
        (
            "import pytest\n@pytest.mark.skip(reason='guard')\n",
            "execution markers changed",
        ),
        (
            "import pytest\n@pytest.fixture(autouse=True)\ndef changed(): pass\n",
            "fixtures or execution markers changed",
        ),
    ],
)
def test_contract_drift_prevents_dispatch(pytester, monkeypatch, source, reason):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    directory = pytester.mkdir("tests")
    original = (
        "from pathlib import Path\ndef test_original(): Path('executed').touch()\n"
    )
    case = directory / "test_case.py"
    case.write_text(original)
    contract = pytester.path / "collection.json"
    arguments = [
        "-p",
        "testmon.sharded_collection",
        "--testmon-collection-contract",
        str(contract),
    ]
    pytester.runpytest_subprocess(
        *arguments, "--collect-only", "tests"
    ).assert_outcomes()
    if not source:
        case.write_text("")
    elif source.startswith("def"):
        case.write_text(original + source)
    else:
        case.write_text(
            original.replace("def test_original", source + "def test_original")
        )

    result = pytester.runpytest_subprocess(
        *arguments, "-p", "xdist", "-n", "2", "--dist", "loadfile", "tests"
    )
    assert result.ret != 0
    result.stdout.fnmatch_lines([f"*{reason}*"])
    assert "replacing crashed worker" not in "\n".join(result.stdout.lines)
    assert not (pytester.path / "executed").exists()


def test_preserves_warm_observations_and_discovers_new_files(pytester, monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    database = pytester.path / "observations.sqlite"
    monkeypatch.setenv("TESTMON_DATAFILE", str(database))
    pytester.makeini("[pytest]\ntestpaths = tests")
    directory = pytester.mkdir("tests")
    (directory / "test_stable.py").write_text("def test_unaffected(): assert True\n")
    arguments = ["-p", "testmon.pytest_testmon", "-p", "xdist", "--testmon"]
    initial = pytester.runpytest_subprocess(*arguments)
    initial.assert_outcomes(passed=1)

    pytester.makeconftest(
        """
        import json
        from pathlib import Path

        def pytest_xdist_node_collection_finished(node, ids):
            with Path("collections.jsonl").open("a") as output:
                output.write(json.dumps(ids) + "\\n")
        """
    )
    new_paths = {}
    for index in range(20):
        relative = f"tests/test_new_{index}.py"
        new_paths.setdefault(sharded_collection.default_owner(relative, 2), relative)
    assert set(new_paths) == {0, 1}
    for relative in new_paths.values():
        (pytester.path / relative).write_text("def test_added(): assert True\n")

    contract = pytester.path / "collection.json"
    pytester.runpytest_subprocess(
        "-p",
        "testmon.sharded_collection",
        "--collect-only",
        "--testmon-collection-contract",
        str(contract),
    ).assert_outcomes()
    sharded = pytester.runpytest_subprocess(
        *arguments,
        "-p",
        "testmon.sharded_collection",
        "-n",
        "2",
        "--dist",
        "loadfile",
        "--testmon-collection-contract",
        str(contract),
    )
    sharded.assert_outcomes(passed=2)
    collections = [
        json.loads(line)
        for line in (pytester.path / "collections.jsonl").read_text().splitlines()
    ]
    assert sorted(collections) == sorted(
        [f"{path}::test_added"] for path in new_paths.values()
    )
    with sqlite3.connect(database) as connection:
        names = {
            name
            for (name,) in connection.execute(
                "SELECT f.path || t.name FROM test t JOIN file f ON f.id = t.file_id "
                "WHERE t.name != '::<collected>'"
            )
        }
    assert names == {
        "tests/test_stable.py::test_unaffected",
        *(f"{path}::test_added" for path in new_paths.values()),
    }


def test_sharded_run_keeps_dependencies_of_deselected_tests_in_the_same_file(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    pytester.makepyfile(
        test_pair="""
        import lib

        def test_f(): assert lib.f()
        def test_g(): assert lib.g()
        """
    )
    arguments = [
        "-p",
        "testmon.pytest_testmon",
        "-p",
        "xdist",
        "-p",
        "testmon.sharded_collection",
        "--testmon",
        "-n",
        "2",
        "--dist",
        "loadfile",
    ]
    lib = pytester.makepyfile(lib="def f(): return 1\ndef g(): return True\n")
    pytester.runpytest_subprocess(*arguments).assert_outcomes(passed=2)
    lib.write_text("def f(): return 22\ndef g(): return True\n")
    pytester.runpytest_subprocess(*arguments).assert_outcomes(passed=1)
    lib.write_text("def f(): return 22\ndef g(): return False\n")
    result = pytester.runpytest_subprocess(*arguments)
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*FAILED test_pair.py::test_g*"])


def test_failed_collection_does_not_prune_previous_observations(pytester, monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    database = pytester.path / "observations.sqlite"
    monkeypatch.setenv("TESTMON_DATAFILE", str(database))
    pytester.makeini("[pytest]\ntestpaths = tests")
    directory = pytester.mkdir("tests")
    broken = directory / "test_broken.py"
    broken.write_text("def test_previously_collected(): assert True\n")
    arguments = ["-p", "testmon.pytest_testmon", "-p", "xdist", "--testmon"]
    pytester.runpytest_subprocess(*arguments).assert_outcomes(passed=1)

    broken.write_text('raise RuntimeError("local collection error")\n\n')
    (directory / "test_other.py").write_text("def test_other(): assert True\n")
    result = pytester.runpytest_subprocess(
        *arguments, "-p", "testmon.sharded_collection", "-n", "2", "--dist", "loadfile"
    )
    assert result.ret != 0
    result.stdout.fnmatch_lines(["*local collection error*"])
    with sqlite3.connect(database) as connection:
        row = connection.execute(
            "SELECT f.path || t.name FROM test t JOIN file f ON f.id = t.file_id "
            "WHERE f.path || t.name = ?",
            ["tests/test_broken.py::test_previously_collected"],
        ).fetchone()
    assert row is not None


def test_proof_repair_runs_only_the_requested_case(pytester, monkeypatch):
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    pytester.makepyfile(
        test_repair="""
        def test_repaired():
            assert True

        def test_not_requested():
            assert False
        """
    )
    monkeypatch.setenv(
        "TESTMON_V2_PROOF_REPAIR", json.dumps(["test_repair.py::test_repaired"])
    )
    result = pytester.runpytest_subprocess(
        "-p",
        "xdist",
        "-p",
        "testmon.pytest_testmon",
        "-p",
        "testmon.proof_events",
        "-p",
        "testmon.sharded_collection",
        "--testmon-noselect",
        "--testmon-nocollect",
        "-n",
        "2",
        "--dist",
        "loadfile",
        "test_repair.py",
    )
    result.assert_outcomes(passed=1)


def test_ordinary_v2_collects_each_file_once_and_saves_the_union(pytester, v2_run):
    pytester.makepyfile(
        **{
            f"test_part_{index}": f"""\
from pathlib import Path
with Path("imports.txt").open("a") as receipt:
    receipt.write("test_part_{index}.py\\n")
def test_first(): pass
def test_second(): pass
"""
            for index in range(4)
        }
    )
    run, calls = v2_run

    run().assert_outcomes(passed=8)

    assert sorted((pytester.path / "imports.txt").read_text().splitlines()) == [
        f"test_part_{index}.py" for index in range(4)
    ]
    uploaded = {
        name
        for request in calls
        if request["method"] == "insert_test_file_fps"
        for name in request["params"][0]
    }
    assert uploaded == {
        f"test_part_{index}.py::test_{name}"
        for index in range(4)
        for name in ("first", "second")
    }


def test_ordinary_v2_worker_loss_preserves_failure_and_continues_its_file(
    pytester, v2_run
):
    pytester.makepyfile(
        test_group="""
        import os
        from pathlib import Path
        import pytest

        @pytest.fixture(scope="module", autouse=True)
        def module_fixture():
            with Path("owners.txt").open("a") as receipt:
                receipt.write(os.environ["PYTEST_XDIST_WORKER"] + "\\n")

        def test_crash():
            if not Path("crashed").exists():
                Path("crashed").touch()
                os._exit(13)

        def test_remainder(): pass
        """
    )
    run, calls = v2_run

    run("--junitxml=out.xml", "--max-worker-restart=1").assert_outcomes(
        failed=1, passed=1
    )

    junit = ElementTree.parse(pytester.path / "out.xml")
    assert [
        (case.attrib["name"], case.find("error") is not None)
        for case in junit.iter("testcase")
    ] == [
        ("test_crash", True),
        ("test_remainder", False),
    ]
    assert len(set((pytester.path / "owners.txt").read_text().splitlines())) == 2
    failed = [
        request["params"][0]["test_group.py::test_crash"]["failed"]
        for request in calls
        if request["method"] == "insert_test_file_fps"
        and "test_group.py::test_crash" in request["params"][0]
        and "failed" in request["params"][0]["test_group.py::test_crash"]
    ]
    assert failed == [True]


def test_shared_collection_reuses_a_result_before_dispatch(pytester, v2_run):
    module = pytester.makepyfile(
        test_example="""
        from pathlib import Path
        from time import monotonic, sleep

        def await_file(name):
            marker = Path(name)
            deadline = monotonic() + 4
            while not marker.exists() and monotonic() < deadline:
                sleep(0.01)
            assert marker.exists()

        def test_first():
            await_file("proof-arrived")

        def test_second():
            await_file("work-announced")

        def test_verified():
            raise RuntimeError("already proved by another run")
        """
    )
    nodeid = "test_example.py::test_verified"
    _, identity = read_source_sha(module)

    def lookup(names):
        if nodeid not in names:
            return []
        (pytester.path / "proof-arrived").touch()
        return [
            {
                "test_name": nodeid,
                "fingerprint": "peer-result",
                "verdict": "passed",
                "path": module.name,
                "contents": identity,
            }
        ]

    def announce(active, candidates):
        if active:
            (pytester.path / "work-announced").touch()
        return []

    run, calls = v2_run
    run(lookup=lookup, announce=announce).assert_outcomes(passed=2)
    assert any(request["method"] == "live_work" for request in calls)
