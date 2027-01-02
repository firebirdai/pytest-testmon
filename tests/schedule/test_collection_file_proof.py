"""Sentences F1 to F9 of docs/design/collection.md: a file's tests as one proof."""

import json
import re

import pytest

from conftest import KEY, FakeStore, Project

A = "test_a.py::<all passed>"
ONE, TWO = "test_a.py::test_one", "test_a.py::test_two"


def field(result, name):
    return re.search(rf"^collection: .*{name}=([\d.]+)", result.out, re.M)[1]


def published(store, name=A):
    return [p for p in store.proofs(file_proofs=True) if p["test"] == name]


def named(store, path="/records"):
    """Every test name the store was sent on this path."""
    if path == "/records":
        return [t for p, b, _ in store.requests if p == path for t in b["tests"]]
    return [q["test"] for p, b, _ in store.requests if p == path for q in b["questions"]]


def test_f1_a_file_whose_all_passed_proof_is_current_is_left_out_without_asking_about_its_tests(project, store):
    project.run()
    [proof] = published(store)
    assert (proof["verdict"], json.loads(proof["record"])["tests"]) == ("passed", [ONE, TWO])
    store.requests.clear()
    result = project.run()
    assert result.uncollected() == (1, 2), result.out
    assert [t for t in named(store) + named(store, "/ask") if "::test_" in t] == []


def test_f2_an_edit_to_anything_one_of_its_tests_depends_on_collects_the_file_again(project, store):
    project.run()
    lib = (project.root / "lib.py").read_text()
    project.write(lib=lib.replace("return 2", "return 1 + 1"))
    result = project.run()
    assert result.uncollected() == (0, 0), result.out
    assert (result.executed, result.proved) == (1, 1), result.out
    result = project.run()  # proved again, under the new fingerprint
    assert result.uncollected() == (1, 2), result.out


@pytest.mark.parametrize("body, args", [
    ("def test_three():\n    assert False\n", ()),
    ("def test_three():\n    pass\n", ("-k", "not three")),
    ("import pytest\n\n@pytest.mark.skip\ndef test_three():\n    pass\n", ()),
    ("def test_three():\n    pass\n", ("test_a.py::test_one",)),
], ids=["failed", "deselected", "unrecorded", "named"])
def test_f3_no_all_passed_proof_for_a_file_with_a_failed_held_deselected_or_unrecorded_test(project, store, body, args):
    with open(project.root / "test_a.py", "a") as file:
        file.write("\n" + body)
    result = project.run(*args)
    assert result.executed >= 1 and published(store) == [], result.out


def test_f3_a_held_test_publishes_nothing_and_the_pass_that_finds_all_proved_does(project, store):
    project.write(test_a="import lib\n\ndef test_one():\n    assert lib.one() == 1\n")
    project.run()
    project.write(test_a="import lib\n\ndef test_one():\n    assert lib.one() == 1\n\ndef test_two():\n    assert lib.two() == 2\n")
    project.run("-k", "test_one")  # records one
    store.requests.clear()
    # Another job holds every unproved piece.
    handle = store.handle

    def hold(path, body, key):
        if path == "/claim" and body["ttl_seconds"] and any(q["test"] == TWO for q in body["questions"]):
            return 200, {"granted": [False] * len(body["questions"])}
        return handle(path, body, key)

    store.handle = hold
    result = project.run(TESTTORRENT_JOB="first")
    assert result.code == 75 and published(store) == [], result.out
    store.handle = handle
    project.run("-k", "test_two")  # the holder finishes it
    assert published(store) == []
    result = project.run()
    assert (result.executed, result.proved) == (0, 2) and len(published(store)) == 1, result.out


FLAKY = "import os\nimport lib\n\ndef test_one():\n    assert lib.one() == 1\n\n" \
    "def test_two():\n    assert lib.two() == 2\n    assert not os.path.exists('flag')\n"


def test_f3_no_all_passed_proof_while_a_failed_verdict_for_one_of_its_tests_is_held(project, store):
    project.write(test_a=FLAKY)
    (project.root / "flag").write_text("")
    project.run("-k", "two")  # fails before any <all passed> record exists
    (project.root / "flag").unlink()
    result = project.run()  # the failed test runs again and passes; the failure is still held
    assert (result.code, result.executed) == (0, 2) and published(store) == [], result.out
    result = project.run()
    assert result.uncollected() == (0, 0) and published(store) == [], result.out


def test_f8_when_a_test_fails_the_files_all_passed_name_is_published_failed_and_the_file_is_collected(project, store):
    project.write(test_a=FLAKY)
    project.run()
    [proof] = published(store)
    (project.root / "flag").write_text("")
    store.override = "unknown"  # a job that asked before any of this was proved
    store.requests.clear()
    result = project.run()
    assert result.code == 1, result.out
    assert [(p["verdict"], p["fingerprint"]) for p in published(store)] == [("failed", proof["fingerprint"])]
    assert len([1 for p, b, _ in store.requests if p == "/records" and A in b["tests"] and len(b["tests"]) == 1]) == 1
    # Both verdicts go out in one request: there is no moment with one and not the other.
    [sent] = [[(x["test"], x["verdict"]) for x in b["proofs"]] for p, b, _ in store.requests
              if p == "/publish" and any(x["test"] == A for x in b["proofs"])]
    assert (A, "failed") in sent and (TWO, "failed") in sent, sent
    store.override = None
    for _ in range(2):  # every later job
        result = project.run()
        assert result.uncollected() == (0, 0) and result.executed == 1, result.out


def test_f9_under_dist_load_a_split_file_gets_its_all_passed_proof(project, store):
    project.write(test_a="import lib\n" + "".join(f"\ndef test_{i}():\n    assert lib.one() == 1\n" for i in range(8)))
    project.run("-n", "2", "--dist", "load")
    [proof] = published(store)
    assert len(json.loads(proof["record"])["tests"]) == 8
    result = project.run("-n", "2", "--dist", "load")
    assert result.uncollected() == (1, 8), result.out


class Proved:
    """200 files with this many tests each, every one proved; then one more run, measured."""

    def __init__(self, root, per_file):
        self.store = FakeStore()
        key = root / "key"
        key.write_text(KEY)
        import os

        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "TESTTORRENT_"))}
        env |= {"TESTTORRENT_STORE": self.store.url, "TESTTORRENT_API_KEY_FILE": str(key)}
        project = Project(root / "project", env)
        project.write(lib="def one():\n    return 1\n")
        body = "".join(f"def test_{i}():\n    assert lib.one()\n\n" for i in range(per_file))
        project.write(**{f"test_{n:03}": "import lib\n\n" + body for n in range(200)})
        # Reads of lib.py in the measured run.
        project.write(conftest=(
            "import os, sys\n\nSEEN = []\n"
            "sys.addaudithook(lambda e, a: SEEN.append(1) if e == 'open' and str(a[0]).endswith('/lib.py') else None)\n\n"
            "def pytest_sessionfinish():\n    if os.environ.get('SEEN'):\n"
            "        open(os.environ['SEEN'], 'w').write(str(len(SEEN)))\n"))
        seeded = project.run("-q", "-n", "4", "--dist", "loadfile", "-p", "no:randomly")
        assert seeded.code == 0, seeded.out[-3000:]
        seen = root / "seen"
        self.seconds, self.requests = [], 0
        for _ in range(3):  # the quickest of three: the machine is shared
            self.store.requests.clear()
            self.result = project.run("-q", SEEN=str(seen))
            self.requests = len(self.store.requests)
            self.seconds.append(float(field(self.result, "decide-seconds")))
        self.reads = int(seen.read_text())


@pytest.fixture(scope="module")
def sizes(tmp_path_factory):
    found = {n: Proved(tmp_path_factory.mktemp(f"proved{n}"), n) for n in (1, 50)}
    yield found
    for proved in found.values():
        proved.store.server.shutdown()


def test_f4_with_every_file_proved_the_requests_grow_with_files_not_tests(sizes):
    small, large = sizes[1], sizes[50]
    assert small.result.uncollected() == (200, 200) and large.result.uncollected() == (200, 10000)
    print("requests", small.requests, large.requests)
    assert large.requests <= small.requests
    assert int(field(large.result, "decide-requests")) == large.requests


def test_f5_with_every_file_proved_the_decision_for_10000_tests_takes_at_most_twice_that_for_200(sizes):
    small, large = min(sizes[1].seconds), min(sizes[50].seconds)
    print("seconds", small, large)
    assert large <= 2 * small


def test_f6_a_dependency_shared_by_many_files_is_read_and_checked_once_per_decision(sizes):
    assert sizes[50].result.uncollected() == (200, 10000) and sizes[50].reads == 1


def test_f7_without_a_current_all_passed_proof_nothing_is_asked_per_test_before_collection(project, store):
    project.run()
    store.records.pop(A, None)
    store.requests.clear()
    result = project.run()
    assert result.uncollected() == (0, 0) and (result.executed, result.proved) == (0, 2), result.out
    sent = [b["tests"] for p, b, _ in store.requests if p == "/records"]
    # After the decision, per test only: the workers' requests (the controller reads a finished file's records too).
    assert [b["tests"] for p, b, _ in store.sent_by("worker") if p == "/records"] == [[ONE], [TWO]], sent
    assert A in sent[0] and ONE not in sent[0]


def test_f8_when_the_files_records_cannot_be_read_the_tests_failure_is_still_published(project, store):
    project.write(test_a=FLAKY)
    project.run()
    (project.root / "flag").write_text("")
    store.override = "unknown"

    def refuse(path, body):
        if path == "/records" and body["tests"] == [A]:
            store.fail = 1

    store.on_request = refuse
    store.requests.clear()
    assert project.run().code == 1
    sent = [(p["test"], p["verdict"]) for path, body, _ in store.requests if path == "/publish" for p in body["proofs"]]
    assert (TWO, "failed") in sent, sent
