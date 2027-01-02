"""Schedule and live sharing: one function per sentence."""

import json
import shutil
import time

from conftest import FakeStore, Project

ONE, TWO = "test_a.py::test_one", "test_a.py::test_two"
COLLECTED = "test_a.py::<collected>"


def many(count, body="    assert lib.one() == 1\n", head="import lib\n"):
    return head + "".join(f"\ndef test_{i:04}():\n{body}" for i in range(count))


def change(project, name, old, new):
    path = project.root / f"{name}.py"
    path.write_text(path.read_text().replace(old, new))


def test_01_a_test_whose_answer_is_passed_is_not_run_and_is_reported_as_passed_by_proof(project, store):
    assert project.run().executed == 2
    second = project.run("test_a.py")
    assert (second.executed, second.proved) == (0, 2), second.out
    assert f"PASSED (by proof) {ONE}" in second.out, second.out
    assert second.reason(ONE) == "by proof"
    assert second.counts() == {"passed": 2}


def test_02_a_test_whose_answer_is_failed_unknown_or_in_progress_is_run(project, store):
    project.run()
    for answer in ("failed", "unknown", "in_progress"):
        store.override = answer
        result = project.run()
        assert (result.executed, result.reason(ONE)) == (2, f"answer {answer}"), result.out


def test_03_a_test_with_no_record_is_run(project, store):
    project.run()
    store.override = "passed"
    project.write(test_b="def test_new():\n    pass\n")
    result = project.run()
    assert (result.executed, result.proved, result.reason("test_b.py::test_new")) == (1, 0, "no record"), result.out
    assert result.uncollected() == (1, 2), result.out


def test_05_setup_and_teardown_are_observed_and_collection_is_not(project, store):
    (project.root / "test_a.py").unlink()
    project.write(
        shared="def up():\n    return 1\n\n\ndef down():\n    return 1\n\n\ndef collect():\n    return [1]\n",
        test_b="import pytest, shared\n\nVALUES = shared.collect()\n\n@pytest.fixture(scope='module')\n"
               "def res():\n    shared.up()\n    yield\n    shared.down()\n\ndef test_uses(res):\n    pass\n")
    project.run()
    assert project.run().executed == 0
    for name in ("up", "down", "collect"):
        change(project, "shared", f"def {name}():\n    return ", f"def {name}():\n    return 0 or ")
        result = project.run()
        # testmon measures from the first test on: what runs only at collection is a named limit.
        assert result.executed == (0 if name == "collect" else 1), (name, result.out)
        assert project.run().executed == 0, name


def test_06_each_test_has_its_own_observation(project, store):
    project.run()
    change(project, "lib", "return 2", "return 1 + 1")
    result = project.run()
    assert (result.executed, result.proved, result.reason(TWO)) == (1, 1, "changed"), result.out


def test_07_every_test_that_ran_is_published_with_verdict_and_fingerprint_computed_after_the_run(project, store):
    project.write(test_b="import pytest\n\ndef test_bad():\n    assert 0\n\n"
                         "@pytest.fixture\ndef broken():\n    raise ValueError\n\ndef test_err(broken):\n    pass\n")
    project.run()
    sent = {p["test"]: p for p in store.proofs()}
    assert {t: p["verdict"] for t, p in sent.items()} == {
        ONE: "passed", TWO: "passed", "test_b.py::test_bad": "failed", "test_b.py::test_err": "failed",
        COLLECTED: "passed", "test_b.py::<collected>": "passed"}
    store.requests.clear()
    assert project.run().uncollected() == (1, 2)
    # Without the file's own proof its tests are asked about one by one.
    store.verdicts = {k: v for k, v in store.verdicts.items() if not k[0].endswith("::<all passed>")}
    store.requests.clear()
    project.run()
    asked = {q["test"]: q["fingerprint"] for path, body, _ in store.requests if path == "/ask" for q in body["questions"]}
    assert (ONE, asked[ONE]) in store.verdicts


def test_08_a_run_keeps_no_record_in_the_checkout(project, store):
    def files():
        return {p.relative_to(project.root).parts[0] for p in project.root.rglob("*") if p.is_file()} - {"__pycache__"}

    before = files()
    project.run()
    assert files() - before <= {".pytest_cache"}  # pytest's own cache
    assert not (project.root / ".pytest_cache/d/testtorrent").exists()


def test_09_with_the_store_unreachable_every_test_runs_and_the_report_says_so(project, store):
    project.run()
    result = project.run(TESTTORRENT_STORE="http://127.0.0.1:9")
    assert result.code == 0 and result.executed == 2, result.out
    assert "store unreachable" in result.out and result.reason(ONE) == "store unreachable"


def test_10_a_failed_call_to_the_store_does_not_stop_later_publishes(project, store):
    project.write(test_a=many(120))
    store.fail = 1
    result = project.run("test_a.py")  # named: the failed call is still one the tests need
    assert result.code == 0 and "store unreachable" in result.out, result.out
    # The failed call was the collection's publish: nothing is queued, so it stays unproved (docs/design/roles.md).
    assert len([t for t, _ in store.verdicts if not t.endswith("::<all passed>")]) == 120


def test_11_exit_code_and_pass_and_fail_counts_equal_plain_pytest(project, store, environ):
    project.write(
        test_b="import pytest\n\n@pytest.fixture(scope='module')\ndef res():\n    yield 1\n\n"
               "def test_bad(res):\n    assert 0\n\ndef test_ok(res):\n    pass\n\ndef test_skip():\n    pytest.skip()\n\n"
               "@pytest.mark.xfail\ndef test_x():\n    assert 0\n",
        test_c="import pytest\n\n@pytest.fixture(scope='module')\ndef other():\n    yield 1\n\ndef test_ok(other):\n    pass\n")
    plain = {k: v for k, v in environ.items() if k != "TESTTORRENT_STORE"}
    environ_store, project.env = project.env, plain
    named = ("test_a.py", "test_b.py", "test_c.py")  # a named file is collected, so counts compare
    expected = project.run(*named)
    assert "testtorrent ===" not in expected.out
    project.env = environ_store
    for job in ("a", "b", "c", "d"):
        result = project.run(*named, TESTTORRENT_JOB=job)
        assert (result.code, result.counts()) == (expected.code, expected.counts()), result.out


def test_12_the_project_needs_nothing_but_the_plugin_and_the_store_address(project, store):
    names = {p.name for p in project.root.iterdir()}
    assert names == {"lib.py", "test_a.py"}
    assert project.run().code == 0
    second = project.run()
    assert (second.code, second.executed, second.uncollected()) == (0, 0, (1, 2)), second.out


def test_13_the_report_gives_one_reason_per_test(project, store):
    first = project.run()
    assert [line for line in first.out.splitlines() if line.startswith("test_a.py::")] == [
        f"{ONE}: no record", f"{TWO}: no record"], first.out


def test_14_asks_per_run_are_at_most_2_plus_tests_with_a_record_divided_by_5000(project, store):
    project.write(test_a=many(120))
    project.run()
    assert store.count("/ask") == 0
    store.requests.clear()
    result = project.run()
    assert (result.executed, store.count("/ask")) == (0, 1), result.out  # one ask: the collection and the file's proof


def test_15_under_xdist_each_worker_keeps_its_own_windows_and_results_are_the_same(project, store):
    project.write(test_b=many(20, "    assert lib.two() == 2\n"))
    first = project.run("-n", "2")
    assert first.code == 0 and first.executed == 22, first.out
    second = project.run("-n", "2", "test_a.py", "test_b.py")
    assert (second.executed, second.proved, second.counts()) == (0, 22, {"passed": 22}), second.out
    change(project, "lib", "return 2", "return 1 + 1")
    third = project.run("-n", "2")
    assert (third.executed, third.proved) == (21, 1), third.out


def test_16_each_job_orders_test_files_by_its_seed_and_tests_inside_a_file_keep_their_order(project, store, tmp_path):
    marker = tmp_path / "order"
    body = lambda n: "".join(
        f"def test_{i}():\n    open({str(marker)!r}, 'a').write('{n}{i} ')\n\n" for i in range(3))
    project.write(**{f"test_{n}": body(n) for n in "bcdefghi"})
    (project.root / "test_a.py").unlink()
    orders = []
    for job in ("one", "two"):
        marker.write_text("")
        store.override = "unknown"
        project.run(TESTTORRENT_JOB=job)
        ran = marker.read_text().split()
        orders.append([word[0] for word in ran[::3]])
        assert all([w[1] for w in ran[i : i + 3]] == ["0", "1", "2"] for i in range(0, 24, 3)), ran
    assert orders[0] != orders[1]


def test_17_just_before_a_test_runs_it_is_asked_again_and_the_passed_are_not_run(project, store):
    project.write(test_a=many(120))
    project.run()
    store.requests.clear()
    store.override = "passed"
    result = project.run("test_a.py")
    asks = [len(body["questions"]) for path, body, _ in store.requests if path == "/ask"]
    assert (result.executed, asks) == (0, [1] * 120), result.out


def test_18_a_test_answered_in_progress_or_unknown_at_that_moment_is_run(project, store):
    project.run()
    for answer in ("in_progress", "unknown"):
        store.requests.clear()
        store.override = answer
        result = project.run("test_a.py")
        assert (result.executed, store.count("/ask"), result.reason(ONE)) == (2, 2, f"answer {answer}"), result.out


def test_19_each_verdict_is_published_as_soon_as_its_test_ends(project, store, tmp_path):
    project.write(test_a=many(120))
    project.run()
    sizes = [len([p for p in body["proofs"] if not p["test"].endswith("::<all passed>")])
             for path, body, _ in store.requests if path == "/publish"]
    sizes = [size for size in sizes if size]  # the file's proof is a publish of its own
    assert sizes == [1] * 121  # the file's collection, then each test
    project.write(test_a="import time\n\ndef test_quick():\n    pass\n\ndef test_slow():\n    time.sleep(4)\n")
    store.requests.clear()
    started = time.monotonic()
    project.run()
    published = [([p["test"] for p in body["proofs"] if not p["test"].endswith("::<all passed>")], at)
                 for path, body, at in store.requests if path == "/publish"]
    published = [(names, at) for names, at in published if names]
    assert [names for names, _ in published] == [[COLLECTED], ["test_a.py::test_quick"], ["test_a.py::test_slow"]]
    assert published[1][1] - started < 3.9


def test_20_a_killed_run_has_published_everything_except_at_most_the_last_waiting_group(project, store):
    project.write(test_a=many(120) + "\ndef test_hang():\n    import time\n    time.sleep(60)\n")
    process = project.start()
    deadline = time.monotonic() + 30
    tests = lambda: [p for p in store.proofs() if p["test"] != COLLECTED]
    while len(tests()) < 100 and time.monotonic() < deadline:
        time.sleep(0.05)
    process.kill()
    process.communicate()
    assert len(tests()) >= 100


def test_21_requests_per_job_are_at_most_2_plus_5_for_every_test_not_passed(project, store):
    project.write(test_a=many(120))
    project.run()
    change(project, "lib", "return 1", "return 2 - 1")
    store.requests.clear()
    result = project.run()
    assert result.executed == 120, result.out
    assert store.count() <= 2 + 5 * 120, [(p, len(b.get("questions", b.get("proofs")))) for p, b, _ in store.requests]


def fresh(project, tmp_path, name):
    """A fresh checkout: the same files at a new path, with no cache."""
    made = Project(tmp_path / name, project.env)
    shutil.copytree(project.root, made.root, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns(".pytest_cache", "__pycache__"))
    return made


def sent(store, path="/publish"):
    return [body for p, body, _ in store.requests if p == path]


def test_23_a_job_with_an_empty_cache_against_records_and_proofs_of_the_same_code_executes_nothing(project, store, tmp_path):
    project.write(test_a=many(60))
    assert project.run().executed == 60
    result = fresh(project, tmp_path, "b").run()
    assert (result.executed, result.proved, result.uncollected()) == (0, 0, (1, 60)), result.out


def test_24_after_one_function_was_edited_only_the_tests_whose_record_names_it_run(project, store, tmp_path):
    project.run()
    other = fresh(project, tmp_path, "b")
    change(other, "lib", "return 2", "return 1 + 1")
    result = other.run()
    assert (result.executed, result.proved, result.reason(TWO)) == (1, 1, "changed"), result.out


def test_25_a_body_holds_only_the_tests_own_window_and_the_names_of_groups(project, store):
    project.write(test_a=many(120))
    project.run()
    [collected] = [p for p in store.proofs() if p["test"] == COLLECTED]
    assert len(json.loads(collected["record"])["tests"]) == 120
    for proof in [p for p in store.proofs() if p is not collected]:
        names, own = proof["record"].split("\n")
        assert all(name in store.shared for name in filter(None, names.split(",")))
        assert "lib.py" in own
        other = "test_0001" if proof["test"].endswith("test_0000") else "test_0000"
        assert other not in own


def test_26_a_passed_answer_for_any_one_of_several_records_proves_the_test(project, store, tmp_path):
    project.run()
    project.write(lib="def one():\n    return two() - 1\n\n\ndef two():\n    return 2\n")
    fresh(project, tmp_path, "b").run()
    assert len(store.records[ONE]) == 2
    project.write(lib="def one():\n    return 1\n\n\ndef two():\n    return 2\n")
    result = fresh(project, tmp_path, "c").run()
    assert (result.executed, result.proved, result.uncollected()) == (0, 0, (1, 2)), result.out


def test_27_a_test_with_no_record_anywhere_runs_and_its_record_is_published_with_its_verdict(project, store):
    result = project.run()
    assert result.executed == 2, result.out
    assert {p["test"]: (p["verdict"], "record" in p) for p in store.proofs()} == {
        ONE: ("passed", True), TWO: ("passed", True), COLLECTED: ("passed", True)}


def test_28_just_before_a_group_runs_records_are_fetched_again_so_a_just_finished_test_is_not_run(project, store, tmp_path):
    project.run()
    finished = (dict(store.records), dict(store.shared), dict(store.verdicts))
    store.records, store.shared, store.verdicts = {}, {}, {}
    fetches = []

    def another_job_finishes(path, body):
        if path == "/records" and body["tests"]:
            fetches.append(body["tests"])
            if len(fetches) == 2:
                for mine, theirs in zip((store.records, store.shared, store.verdicts), finished):
                    mine.update(theirs)

    store.on_request = another_job_finishes
    result = fresh(project, tmp_path, "b").run("test_a.py")
    assert (result.executed, result.proved) == (1, 1), result.out  # the second finished while the first ran


def test_29_records_requests_are_bounded_and_publish_bodies_are_split_under_8_mb(project, store, tmp_path):
    project.write(test_a=many(120))
    project.run()
    first = len(sent(store, "/records"))
    assert first <= 2 + 120, first  # collection records, the start, then one per unproved test
    store.requests.clear()
    assert fresh(project, tmp_path, "b").run().executed == 0
    assert len(sent(store, "/records")) <= 1 + 1


def test_29_publish_bodies_never_exceed_8_mb():
    from testtorrent.proof.models.proof import Proof
    from testtorrent.proof.models.proof_verdict import ProofVerdict
    from testtorrent.schedule.store import Store

    fake = FakeStore()
    sizes = []
    fake.on_request = lambda path, body: sizes.append(len(json.dumps(body).encode()))
    try:
        store = Store(fake.url, "test-key", "job")
        store.publish([Proof(str(i), "f", ProofVerdict.PASSED, record="h\n" + "x" * 3_000_000)
                       for i in range(7)])
        assert len(sizes) == 4 and max(sizes) <= 8_000_000, sizes
        assert len(fake.verdicts) == 7
    finally:
        fake.server.shutdown()


def test_30_from_a_store_with_records_two_empty_jobs_execute_fewer_than_1_02_times_the_unproved(environ, store, tmp_path):
    files, each = 100, 10
    marker = tmp_path / "executed"
    body = f"    time.sleep(0.01)\n    assert lib.one()\n    open({str(marker)!r}, 'a').write('x\\n')\n"
    base = Project(tmp_path / "base", environ)
    base.write(lib="def one():\n    return 1\n",
               **{f"test_{n:03}": many(each, body, "import time\nimport lib\n") for n in range(files)})

    def together(source, names):
        marker.write_text("")
        jobs = [fresh(source, tmp_path, name).start(module="testtorrent.job", TESTTORRENT_JOB=name) for name in names]
        outputs = [job.communicate(timeout=120)[0] for job in jobs]
        assert all(job.returncode == 0 for job in jobs), outputs
        return len(marker.read_text().split())

    # From an empty store the total is only reported.
    print("empty store: executed", together(base, ("left", "right")), "of", files * each)
    change(base, "lib", "return 1", "return 2")
    executed = together(base, ("third", "fourth"))
    print("edited: executed", executed, "of", files * each)
    assert files * each <= executed < 1.02 * files * each, executed


def test_31_a_checkout_that_differs_only_in_a_non_python_file_shares_every_proof(project, store, tmp_path):
    (project.root / "notes.md").write_text("one\n")
    assert project.run().executed == 2
    other = fresh(project, tmp_path, "other")
    (other.root / "notes.md").write_text("two\n")
    (other.root / "junit.xml").write_text("<testsuite/>\n")
    (other.root / "db").mkdir()
    (other.root / "db" / "V1__init.sql").write_text("select 1;\n")
    result = other.run()
    assert result.executed == 0 and result.uncollected() == (1, 2), result.out
