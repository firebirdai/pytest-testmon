"""Sentences B1 to B10 of docs/design/swarm.md."""

import random
import re
from pathlib import Path

ONE, TWO = "test_a.py::test_one", "test_a.py::test_two"
NAMES = "abcdefgh"
RECORD = """import os

def pytest_collection_finish(session):
    with open("order-" + os.environ.get("PYTEST_XDIST_WORKER", "main"), "w") as log:
        log.write("\\n".join(item.nodeid for item in session.items))
"""


def files(project):
    (project.root / "test_a.py").unlink()
    (project.root / "conftest.py").write_text(RECORD)
    # Different sizes: a re-sort by size would give every job one order.
    project.write(**{f"test_{n}": "".join(f"def test_{i}():\n    pass\n\n" for i in range(k + 1))
                     for k, n in enumerate(NAMES)})


def order(project, worker):
    return (project.root / f"order-{worker}").read_text().split()


def file_order(tests):
    return list(dict.fromkeys(t.split("::")[0] for t in tests))


def asked(store):
    return [[q["test"] for q in body["questions"]] for path, body, _ in store.requests if path == "/ask"]


def line(result):
    return [l for l in result.out.splitlines() if l.startswith("swarm: ")]


def test_b1_two_jobs_order_the_files_differently_and_every_worker_of_a_job_sees_the_same_order(project, store):
    files(project)
    seen = []
    for job in ("one", "two"):
        result = project.run("-n", "2", TESTTORRENT_JOB=job)
        assert result.code == 0, result.out
        assert order(project, "gw0") == order(project, "gw1")
        seen.append(file_order(order(project, "gw0")))
    assert seen[0] != seen[1]


def test_b1_under_loadfile_the_job_order_is_not_re_sorted_by_size_and_the_header_says_so(project, store):
    files(project)
    (project.root / "conftest.py").write_text(
        RECORD + "\ndef pytest_runtest_logstart(nodeid):\n    open('ran', 'a').write(nodeid + '\\n')\n")
    result = project.run("-n", "1", "--dist", "loadfile", TESTTORRENT_JOB="one")
    assert "--no-loadscope-reorder" in result.out, result.out
    ran = (project.root / "ran").read_text().split()
    assert file_order(ran) == file_order(order(project, "gw0")), result.out


def test_b2_tests_of_one_file_stay_together_and_in_their_collected_order(project, store):
    files(project)
    project.run(TESTTORRENT_JOB="one")
    tests = order(project, "main")
    assert tests == [f"{f}::test_{i}" for f in file_order(tests) for i in range(NAMES.index(f[5]) + 1)]


def test_b3_the_chosen_distribution_mode_is_not_replaced(project, store):
    store.override = "unknown"
    result = project.run("-n", "2", "--dist", "each")
    assert result.code == 0 and result.counts() == {"passed": 4}, result.out


def test_b4_just_before_a_test_runs_it_alone_is_asked_about_and_a_passed_answer_skips_it_by_proof(project, store):
    project.run()
    store.requests.clear()
    result = project.run("test_a.py")
    assert asked(store) == [[ONE], [TWO]], result.out
    assert (result.executed, result.proved) == (0, 2), result.out
    assert f"PASSED (by proof) {ONE}" in result.out, result.out
    assert line(result) == ["swarm: unproved=0 run-here=0 proved-elsewhere=2 store=ok"], result.out


def test_b5_a_failed_answer_or_none_runs_it(project, store):
    project.run()
    for answer in ("failed", "unknown"):
        store.override = answer
        result = project.run()
        assert (result.executed, result.reason(ONE)) == (2, f"answer {answer}"), result.out


def test_b6_a_verdict_is_published_before_the_next_tests_question_is_asked(project, store):
    project.run()
    store.requests.clear()
    store.override = "unknown"
    project.run("test_a.py")
    calls = [(path, [x["test"] for x in body.get("questions", body.get("proofs")) if not x["test"].endswith("::<all passed>")])
             for path, body, _ in store.requests if path != "/records"]
    calls = [(path, names) for path, names in calls if names]  # the file's proof is a publish of its own
    # Publishing releases the claim on the same key: no release call (docs/design/roles.md, rule L7).
    assert calls == [("/publish", ["test_a.py::<collected>"]), ("/ask", [ONE]), ("/claim", [ONE]), ("/publish", [ONE]),
                     ("/ask", [TWO]), ("/claim", [TWO]), ("/publish", [TWO])]


def test_b7_a_wire_error_runs_the_test_and_the_job_carries_on(project, store):
    project.run()
    store.broken.add("/ask")
    result = project.run()
    assert result.code == 0 and result.executed == 2, result.out
    assert line(result) == ["swarm: unproved=2 run-here=2 proved-elsewhere=0 store=unreachable"], result.out


def test_b8_each_worker_prints_the_line(project, store):
    assert line(project.run()) == ["swarm: unproved=2 run-here=2 proved-elsewhere=0 store=ok"]
    store.override = "unknown"
    result = project.run("-n", "2")
    assert line(result) == 2 * ["swarm: unproved=1 run-here=1 proved-elsewhere=0 store=ok"], result.out


def test_b9_the_plugin_names_no_internal_of_the_parallel_runner():
    banned = re.compile(r"\b(item_index|nextitem_index|torun|WorkerInteractor|make_scheduler|xdist\.scheduler)\b|make_scheduler")
    source = Path(__file__).parents[2] / "src/testtorrent"
    assert [str(p) for p in source.rglob("*.py") if banned.search(p.read_text())] == []


def test_b10_one_run_has_one_job_name_with_or_without_workers_whether_or_not_testtorrent_job_is_set(project, store):
    project.run()  # something recorded, so the next runs decide about the collection
    store.override = "unknown"  # and then collect, so that the run asks after the decision too
    for args in ((), ("-n", "2")):
        for env in ({}, {"TESTTORRENT_JOB": "named"}):
            store.requests.clear()
            result = project.run(*args, **env)
            names = {body.get("holder", body.get("job")) for _, body, _ in store.requests} - {None}  # a claim and a publish name it
            assert len(names) == 1 and (not env or names == {"named"}), (args, env, names, result.out)


def test_a_job_prints_its_name_and_its_file_order_seed_in_its_first_output_line(project, store):
    files(project)
    for args, env in (((), {"TESTTORRENT_JOB": "named"}), (("-q",), {}), (("-n", "2"), {})):
        store.override = "unknown"
        result = project.run(*args, **env)
        first = result.out.splitlines()[0]
        found = re.fullmatch(r"testtorrent: job=(\S+) file-order-seed=(\S+)", first)
        assert found and found[1] == env.get("TESTTORRENT_JOB", found[1]), result.out
        # the printed seed gives the printed order again
        expected = sorted(f"test_{n}.py" for n in NAMES)
        random.Random(found[2]).shuffle(expected)
        assert file_order(order(project, "gw0" if "-n" in args else "main")) == expected, result.out
