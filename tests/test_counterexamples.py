"""What a person sees of "Counterexamples every change must pass".

From graph.md, "Counterexamples every change must pass":

> Each names a case a wrong program gets wrong.
"""

import uuid

import pytest
from tests.conftest import Project
from tests.support_c import Gate, Proxy, Retention, background, fails_when, numbers
from tests.support_a import computed, functions, passes, uses
from tests.support_b import session_fixture


def test_when_two_overlapping_pull_requests_run_together_and_a_newer_run_fails_a_test_a_peer_had_passed_the_run_reports_that_test_failed(project: Project) -> None:
    """When two overlapping pull requests run together and a newer run fails a test a peer had passed, the run reports that test failed."""
    gate = Gate.beside(project)
    vat, flag = fails_when(project, "test_vat")
    project.write("test_a.py", vat)
    project.write("test_b.py", gate.test(project, "test_stall"))
    newer = project.copy("newer")
    newer.write("test_c.py", project.noting("test_new"))
    older = background(project)
    gate.reached()
    flag.touch()
    assert newer.pytest("--testtorrent-again", "test_a.py").code == 1
    gate.open()
    ran = older.result()
    assert ran.code == 1, ran.output
    assert "1 failed (answered earlier)" in ran.output


def test_when_a_guard_that_read_a_starts_to_read_b_never_seen_before_a_later_change_to_b_runs_the_test_again_and_a_later_change_to_a_does_not(project: Project) -> None:
    """When a guard that read A starts to read B, never seen before, a later change to B runs the test again and a later change to A does not."""
    project.write("mode.txt", "a")
    project.write("a.txt", "1")
    project.write("b.txt", "1")
    reads = f"assert {project.marker!r}\n    name = open('mode.txt').read()\n    assert open(name + '.txt').read()"
    project.write("test_a.py", project.noting("test_guard", reads))
    passes(project)
    project.write("mode.txt", "b")
    passes(project)
    assert project.ran == ["test_guard"] * 2
    project.write("b.txt", "2")
    passes(project)
    assert project.ran == ["test_guard"] * 3
    project.write("a.txt", "2")
    assert "1 answered earlier" in passes(project).output
    assert project.ran == ["test_guard"] * 3


def test_when_an_unused_sibling_the_consumed_value_and_the_guard_are_each_changed_alone_only_the_last_two_run_the_test_again(project: Project) -> None:
    """When an unused sibling, the consumed value and the guard are each changed alone, only the last two run the test again."""
    reads = "import pricing\n    assert pricing.enabled() and pricing.vat()"
    project.write("pricing.py", functions(project, enabled=1, vat=20, duty=5))
    project.write("test_a.py", project.noting("test_vat", reads))
    passes(project)
    project.write("pricing.py", functions(project, enabled=1, vat=20, duty=6))
    assert "1 answered earlier" in passes(project).output
    assert project.ran == ["test_vat"]
    project.write("pricing.py", functions(project, enabled=1, vat=21, duty=6))
    passes(project)
    assert project.ran == ["test_vat"] * 2
    project.write("pricing.py", functions(project, enabled=2, vat=21, duty=6))
    passes(project)
    assert project.ran == ["test_vat"] * 3


def test_when_two_unrelated_revisions_each_produced_one_input_of_a_question_and_a_third_holds_both_inputs_its_run_answers_the_question_without_running_either_producer_again(project: Project) -> None:
    """When two unrelated revisions each produced one input of a question and a third holds both inputs, its run answers the question without running either producer again."""
    project.write("left.py", functions(project, left=1))
    project.write("right.py", functions(project, right=1))
    project.write("test_left.py", uses(project, "test_left", "import left", "assert left.left()"))
    project.write("test_right.py", uses(project, "test_right", "import right", "assert right.right()"))
    project.write("test_both.py", uses(project, "test_both", "import left\nimport right", "assert left.left() + right.right()"))
    passes(project)
    one, two = project.copy("one"), project.copy("two")
    one.write("left.py", functions(project, left=2))
    two.write("right.py", functions(project, right=2))
    passes(one)
    passes(two)
    third = one.copy("third")
    third.write("right.py", functions(project, right=2))
    before = len(project.ran)
    # Both producers, the two splits, are answered: only the question that needs both is computed.
    assert computed(passes(third)) == 1
    assert project.ran[before:] == ["test_both"]


def test_when_a_producer_changes_and_the_value_its_consumer_reads_stays_the_same_the_tests_of_the_consumer_are_answered_earlier(project: Project) -> None:
    """When a producer changes and the value its consumer reads stays the same, the tests of the consumer are answered earlier."""
    project.write("table.py", functions(project, price=10, label="old"))
    project.write("test_a.py", uses(project, "test_price", "import table", "assert table.price() == 10"))
    passes(project)
    project.write("table.py", functions(project, price=10, label="new"))
    assert "1 answered earlier" in passes(project).output
    assert project.ran == ["test_price"]


def test_when_a_session_fixture_s_clean_up_fails_after_four_thousand_tests_passed_the_four_thousand_call_answers_stay_published_and_the_run_reports_the_tests_that_require_the_clean_up_failed(project: Project) -> None:
    """When a session fixture's clean-up fails after four thousand tests passed, the four thousand call answers stay published and the run reports the tests that require the clean-up failed."""
    project.write("conftest.py", session_fixture(project, "raise RuntimeError('left open')"))
    log = str(project.path.parent / "calls.log")
    many = "import pytest\n\n\n@pytest.mark.parametrize('n', range(4000))\ndef test_many(seen, n):\n"
    project.write("test_many.py", many + f"    with open({log!r}, 'a') as calls: calls.write('.')\n")
    first = project.pytest("-q")
    assert first.code == 1
    assert "4000 passed, 4000 errors" in first.output
    again = project.pytest("-q")
    assert again.code == 1
    assert "4000 failed (answered earlier)" in again.output
    assert "computed 0 questions" in again.said[-1]
    assert (project.path.parent / "calls.log").read_text() == "." * 4000


def test_when_the_connection_to_the_server_drops_and_returns_during_any_of_these_transitions_the_run_ends_with_the_same_report_and_exit_code_as_without_the_drop(project: Project, proxy: Proxy) -> None:
    """When the connection to the server drops and returns during any of these transitions, the run ends with the same report and exit code as without the drop."""
    text = project.noting("test_vat") + project.noting("test_rate", "assert 0, 'wrong rate'")
    project.write("test_tax.py", text)
    other = Project(project.path.parent / "other", project.server, uuid.uuid4().hex)
    other.path.mkdir()
    other.write("pytest.ini", "[pytest]\n")
    other.write("test_tax.py", text)
    without = other.pytest()
    for method, route in (
        ("PUT", "/v2/runs/[^/]+$"),
        ("POST", "/exchanges$"),
        ("GET", "/plan"),
        ("PUT", "/attempts/"),
        ("PUT", "/observations/"),
        ("PUT", "/completion$"),
    ):
        proxy.lose_reply(method, route)
    ran = project.pytest(TESTTORRENT_URL=proxy.url)
    assert proxy.lost == 6
    assert ran.code == without.code == 1
    assert "1 failed, 1 passed" in ran.output and "1 failed, 1 passed" in without.output
    assert "not shared" not in ran.output and "refused" not in ran.output


def test_when_a_run_of_main_opened_with_keep_main_is_run_again_after_a_pull_request_that_shared_a_test_with_it_has_closed_and_14_days_and_a_removal_pass_have_gone_by_it_finds_the_shared_test_answered_and_computes_nothing_for_it(project: Project, retention: Retention) -> None:
    """When a run of main opened with `keep` `main` is run again after a pull request that shared a test with it has closed and 14 days and a removal pass have gone by, it finds the shared test answered and computes nothing for it."""
    project.write("test_shared.py", project.noting("test_shared"))
    branch = project.copy("branch")
    branch.write("test_own.py", project.noting("test_own"))
    kept = {"TESTTORRENT_URL": retention.url, "TESTTORRENT_API_KEY": retention.api_key}
    assert project.pytest(TESTTORRENT_KEEP="main", **kept).code == 0
    assert branch.pytest(**kept).code == 0
    retention.after_fourteen_days()
    ran = project.pytest(TESTTORRENT_KEEP="main", **kept)
    assert ran.code == 0
    assert numbers(ran)["computed"] == 0
    assert project.ran == ["test_shared", "test_own"]


def test_when_two_tests_call_a_memoised_function_and_what_it_read_changes_both_run_again_whichever_of_them_ran_first(project: Project) -> None:
    """When two tests call a memoised function and what it read changes, both run again whichever of them ran first."""
    project.write("rate.txt", "1")
    project.write(
        "rates.py",
        f"import functools\n\nMARK = {project.marker!r}\n\n\n@functools.lru_cache\ndef rate():\n"
        "    with open('rate.txt') as file:\n        return file.read()\n",
    )
    project.write("test_a.py", uses(project, "test_first", "from rates import rate", "assert rate()"))
    project.write("test_b.py", uses(project, "test_second", "from rates import rate", "assert rate()"))
    passes(project, "test_a.py", "test_b.py")
    project.write("rate.txt", "2")
    passes(project, "test_b.py", "test_a.py")
    project.write("rate.txt", "3")
    passes(project, "test_a.py", "test_b.py")
    assert project.ran == ["test_first", "test_second", "test_second", "test_first", "test_first", "test_second"]


def test_when_ci_writes_a_left_out_env_with_other_bytes_only_the_tests_that_read_it_run(project: Project) -> None:
    """When CI writes a left-out `.env` with other bytes, only the tests that read it run."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = .env\n")
    project.write("test_env.py", project.noting("test_reads", "open('.env').read()"))
    project.write("test_other.py", project.noting("test_other"))
    project.write(".env", "TOKEN=one\n")
    assert project.pytest().code == 0
    assert numbers(project.pytest())["computed"] == 0
    project.write(".env", "TOKEN=two\n")
    assert project.pytest().code == 0
    assert sorted(project.ran) == ["test_other", "test_reads", "test_reads"]
