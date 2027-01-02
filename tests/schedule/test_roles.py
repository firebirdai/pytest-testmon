"""Sentences R0 to R9 of docs/design/roles.md: the worker knows one test; the controller knows the job."""

import ast
import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeStore

from testtorrent.schedule.store import Store
from testtorrent.schedule.worker import Worker

JOB = {"TESTTORRENT_JOB": "one-job"}
SOURCE = Path(__file__).parents[2] / "src/testtorrent/schedule/worker.py"


def shared_group(project):
    """A test file whose tests depend on a module none of them runs: their records name a group."""
    project.write(hub="X = 1\n", test_a="import hub\nimport lib\n\ndef test_one():\n    assert lib.one() == 1\n\n"
                                       "def test_two():\n    assert lib.two() == 2\n\n"
                                       "def test_three():\n    assert lib.one() < lib.two()\n")


def named(path, body):
    """The tests a request names."""
    if path == "/records":
        return set(body["tests"])
    return {item["test"] for item in body.get("questions", body.get("proofs"))}


def by_test(store):
    found = {}
    for path, body, _ in store.sent_by("worker"):
        [test] = named(path, body)
        found.setdefault(test, []).append((path, json.dumps(body, sort_keys=True)))
    return found


def test_r0_a_worker_process_per_test_equals_one_long_lived_worker(project, store):
    shared_group(project)
    project.run(**JOB)
    lib = (project.root / "lib.py").read_text()
    project.write(lib=lib.replace("return 2", "return 1 + 1"))  # two tests to run again, one proved
    seeded = copy.deepcopy((store.records, store.shared, store.verdicts))
    tests = [f"test_a.py::test_{n}" for n in ("one", "two", "three")]

    def job(runs):
        store.records, store.shared, store.verdicts = copy.deepcopy(seeded)
        store.claims.clear()
        store.requests.clear()
        outcomes = {}
        for args in runs:
            result = project.run(*args, **JOB)
            outcomes |= {t: result.reason(t) for t in (args or tests)}
        return by_test(store), outcomes, store.verdicts

    together = job([()])
    apart = job([(test,) for test in tests])
    of_tests = [{k: v for k, v in run[2].items() if "<" not in k[0]} for run in (together, apart)]
    assert together[1] == apart[1] and of_tests[0] == of_tests[1]
    assert together[0] == apart[0]


def test_r1_r7_the_worker_has_the_listed_attributes_and_nothing_of_a_test_after_it(project, store):
    assert Worker.__slots__ == ("settings", "store", "engine", "left_out", "in_hand")
    project.write(conftest="""import pytest

@pytest.hookimpl(trylast=True)
def pytest_runtest_logfinish(nodeid):
    worker = CONFIG.pluginmanager.get_plugin("testtorrent-run")
    if worker is not None:
        open("held", "a").write(f"{worker.in_hand is None} {hasattr(worker, '__dict__')}\\n")

def pytest_configure(config):
    global CONFIG
    CONFIG = config
""")
    for args in ((), ("-n", "2"), ()):
        (project.root / "held").unlink(missing_ok=True)
        project.run(*args, "test_a.py")  # named: never left out
        assert (project.root / "held").read_text().split("\n")[:-1] == ["True False"] * 2, args


def test_r2_every_request_of_a_worker_names_exactly_one_test(project, store):
    shared_group(project)
    project.run()
    project.run("-n", "2")
    project.write(lib="def one():\n    return 1\n\n\ndef two():\n    return 1 + 1\n")
    project.run("-n", "2")
    sent = store.sent_by("worker")
    assert {path for path, _, _ in sent} == {"/records", "/ask", "/claim", "/publish"}
    assert [(p, b) for p, b, _ in sent if len(named(p, b)) != 1] == []
    project.write(lib="def one():\n    return 0\n\n\ndef two():\n    return 2\n")
    store.requests.clear()
    project.run("test_a.py")
    whole = "test_a.py::<all passed>"
    for path, body, _ in store.sent_by("worker"):
        # On a failed verdict the worker also names the whole-file proof that contains the test.
        failed = path == "/publish" and any(p["verdict"] == "failed" for p in body["proofs"])
        tests = named(path, body) - ({whole} if failed else set())
        assert len(tests) == 1 and (tests != {whole} or path == "/records"), (path, body)


def test_r3_the_worker_module_imports_the_store_the_seam_and_the_settings_only():
    ours = set()
    for node in ast.walk(ast.parse(SOURCE.read_text())):
        if isinstance(node, ast.ImportFrom) and (node.level or node.module.startswith("testtorrent")):
            ours.add("." * node.level + node.module)
        if isinstance(node, ast.Import):
            assert not any(a.name.startswith("testtorrent") for a in node.names)
    assert ours == {".records", ".settings", ".store", "testtorrent.selection_testmon"}


def file_proofs(store):
    return [p for p in store.proofs(file_proofs=True) if p["test"] == "test_a.py::<all passed>"]


@pytest.mark.parametrize("runs", [[("-n", "2", "--dist", "load")], [("-k", "one or two"), ()]],
                         ids=["two-workers", "proved-by-another-job"])
def test_r4_the_controller_publishes_the_file_proof_when_the_last_test_ended_well(project, store, runs):
    shared_group(project)
    for args in runs:
        store.requests.clear()
        project.run(*args)
    [proof] = file_proofs(store)
    assert len(json.loads(proof["record"])["tests"]) == 3
    assert [r for r in store.sent_by("worker") if r[0] == "/publish" and any("<" in p["test"] for p in r[1]["proofs"])] == []
    assert project.run().uncollected() == (1, 3)


def test_r5_the_controllers_requests_grow_with_files_not_tests(project, store):
    (project.root / "test_a.py").unlink()
    counts = []
    for tests in (1, 10):
        store.records, store.shared, store.verdicts = {}, {}, {}
        store.requests.clear()
        body = "".join(f"def test_{i}():\n    assert lib.one()\n\n" for i in range(tests))
        project.write(**{f"test_{n}": "import lib\n\n" + body for n in range(8)})
        result = project.run("-p", "no:cacheprovider")
        assert result.executed == 8 * tests, result.out
        counts.append(len(store.sent_by("controller")))
    assert counts[0] == counts[1], counts


def test_r6_the_printed_counts_equal_the_reports(project, store):
    shared_group(project)
    project.run("-k", "one")
    result = project.run("-n", "2")
    reasons = [line.split(": ", 1)[1] for line in result.out.splitlines() if line.startswith("test_a.py::")]
    proved = reasons.count("by proof")
    assert (len(reasons), result.executed, result.proved) == (3, 3 - proved, proved) and proved == 1, result.out
    swarm = [line.split() for line in result.out.splitlines() if line.startswith("swarm: ")]
    assert len(swarm) == 2 and sum(int(w[3].split("=")[1]) for w in swarm) == proved, result.out


def test_r1_a_claimed_test_holds_no_claim_when_it_ends_with_or_without_a_verdict(project, store):
    project.write(test_a="import pytest\nimport lib\n\ndef test_skips_itself():\n    pytest.skip('no')\n\n"
                         "def test_passes():\n    assert lib.one()\n")
    for _ in range(2):  # claimed under "unrecorded", then under the fingerprint of a record
        project.run("test_a.py")
        assert store.held() == []
        project.write(lib="def one():\n    return 2 - 1\n")
    claimed = [q["test"] for p, b, _ in store.requests if p == "/claim" and b["ttl_seconds"] for q in b["questions"]]
    assert "test_a.py::test_skips_itself" in claimed


def breaker(monkeypatch):
    """A store that refuses every call, a clock held by the test, and the requests that arrived."""
    now = [1000.0]
    monkeypatch.setattr("testtorrent.schedule.store.time", SimpleNamespace(monotonic=lambda: now[0]))
    fake = FakeStore()
    fake.fail = 100
    return fake, Store(fake.url, "test-key", "job"), now


def test_r8_after_3_failed_calls_nothing_is_sent(monkeypatch):
    fake, client, _ = breaker(monkeypatch)
    try:
        assert [client.records(["t"], []) for _ in range(5)] == [None] * 5
        assert len(fake.requests) == 3 and client.unreachable
    finally:
        fake.server.shutdown()


def test_r9_30_seconds_later_it_tries_again(monkeypatch):
    fake, client, now = breaker(monkeypatch)
    try:
        for _ in range(3):
            client.records(["t"], [])
        fake.fail = 0
        now[0] += 29.9
        assert client.records(["t"], []) is None and len(fake.requests) == 3
        now[0] += 0.2
        assert client.records(["t"], []) is not None and len(fake.requests) == 4
    finally:
        fake.server.shutdown()
