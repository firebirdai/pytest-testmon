"""Sentences K1 to K8 of docs/design/claims.md: a test another job holds is left to it."""

import subprocess
import sys
import time

ONE, TWO = "test_a.py::test_one", "test_a.py::test_two"
WORK_REMAINS = 75


def hold(store, test, seconds):
    """Another job holds this test, which has no record yet."""
    store.claims[test, "unrecorded"] = "another-job", time.monotonic() + seconds


def job(project, *args):
    done = subprocess.run(
        [sys.executable, "-m", "testtorrent.job", "-rA", *args], cwd=project.root, env=project.env,
        capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout


def test_k1_a_test_held_by_another_job_is_not_run_in_this_pass(project, store):
    hold(store, ONE, 600)
    result = project.run()
    assert result.reason(ONE) == "held elsewhere"
    assert result.executed == 1
    assert [p["test"] for p in store.proofs() if "verdict" in p and p["test"] == ONE] == []


def test_k2_a_test_this_job_claimed_is_run_and_its_verdict_published(project, store):
    result = project.run(TESTTORRENT_JOB="mine")
    assert result.executed == 2
    assert store.claims[ONE, "unrecorded"][0] == "mine"
    assert {p["test"] for p in store.proofs() if p.get("verdict") == "passed"} >= {ONE, TWO}


def test_k3_two_jobs_claiming_one_test_exactly_one_runs_it(project, store, tmp_path):
    marker = tmp_path / "ran"
    project.write(test_a=f"import time\n\ndef test_slow():\n    open({str(marker)!r}, 'a').write('x\\n')\n    time.sleep(3)\n")
    first = project.start(TESTTORRENT_JOB="first")
    while not store.claims:
        time.sleep(0.05)
    second = project.run("-p", "no:cacheprovider", TESTTORRENT_JOB="second")
    first.communicate(timeout=60)
    assert second.reason("test_a.py::test_slow") == "held elsewhere"
    assert second.code == WORK_REMAINS and first.returncode == 0
    assert marker.read_text() == "x\n"


def test_k4_a_pass_with_a_held_test_exits_with_work_remains(project, store):
    hold(store, ONE, 600)
    assert project.run().code == WORK_REMAINS
    store.claims.clear()
    assert project.run().code == 0


def test_k4_a_failure_keeps_pytests_own_exit_code(project, store):
    project.write(test_b="def test_bad():\n    assert False\n")
    hold(store, ONE, 600)
    assert project.run().code == 1


def test_k5_k6_the_job_passes_until_nothing_is_held_and_takes_an_expired_claim(project, store):
    hold(store, ONE, 2)
    code, out = job(project)
    assert code == 0
    assert out.count(" executed, ") >= 2  # more than one pass
    assert any(p["test"] == ONE and p.get("verdict") == "passed" for p in store.proofs())


def test_k5_a_failure_in_any_pass_fails_the_job(project, store):
    project.write(test_b="def test_bad():\n    assert False\n")
    hold(store, ONE, 2)
    code, _ = job(project)
    assert code == 1


def test_k7_a_pass_keeps_nothing_about_held_tests_between_passes(project, store):
    hold(store, ONE, 600)
    project.run()
    kept = [p for p in project.root.rglob("*") if p.is_file() and "held" in p.read_text(errors="ignore")]
    assert kept == []


def test_k8_store_unreachable_every_test_runs_in_one_pass(project, store):
    store.broken.add("/claim")
    code, out = job(project)
    assert code == 0
    assert out.count(" executed, ") == 1
    assert "2 executed" in out
