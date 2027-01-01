"""What a person sees of "Use it".

From README.md, "Use it":

> When a test answered by a run of the whole suite is then chosen by its directory, its file, its node id, `-k` or `-m`, the run reports it as answered earlier.
"""

import re

import pytest
from tests.conftest import Project
from tests.support_integrator import refusing_one
from tests.support_c import fails_when


def test_when_pytest_is_run_with_testtorrent_peers_4_the_first_line_says_4_peers_and_every_test_is_reported_exactly_once(project: Project) -> None:
    """When pytest is run with `--testtorrent-peers 4`, the first line says `4 peers` and every test is reported exactly once."""
    project.write("test_many.py", "".join(project.noting(f"test_{n}") for n in range(8)))
    ran = project.pytest("--testtorrent-peers", "4", "-v")
    assert ran.code == 0, ran.output
    assert ran.said[0] == "testtorrent: 0 answered earlier, 8 to run, 4 peers"
    reported = re.findall(r"test_many\.py::(test_\d) PASSED", ran.output)
    assert sorted(reported) == [f"test_{n}" for n in range(8)]
    assert sorted(project.ran) == [f"test_{n}" for n in range(8)]
    assert "8 passed" in ran.output


def test_when_pytest_is_run_with_testtorrent_peers_4_and_x_the_first_line_says_4_peers_and_the_run_stops_at_the_first_failure(project: Project) -> None:
    """When pytest is run with `--testtorrent-peers 4` and `-x`, the first line says `4 peers` and the run stops at the first failure."""
    failing = project.noting("test_first", "assert 0")
    slow = "".join(project.noting(f"test_{n}", "import time\n    time.sleep(1)") for n in range(20))
    project.write("test_many.py", failing + slow)
    ran = project.pytest("--testtorrent-peers", "4", "-x")
    assert ran.code == 1, ran.output
    assert ran.said[0] == "testtorrent: 0 answered earlier, 21 to run, 4 peers"
    assert "stopping after 1 failures" in ran.output
    assert len(project.ran) < 10


def test_when_a_test_answered_by_a_run_of_the_whole_suite_is_then_chosen_by_its_directory_its_file_its_node_id_k_or_m_the_run_reports_it_as_answered_earlier(project: Project) -> None:
    """When a test answered by a run of the whole suite is then chosen by its directory, its file, its node id, `-k` or `-m`, the run reports it as answered earlier."""
    project.write("tests/test_tax.py", "import pytest\n\n\n@pytest.mark.money\n" + project.noting("test_vat"))
    project.write("pytest.ini", "[pytest]\nmarkers = money\n")
    assert project.pytest().code == 0
    for chosen in (["tests"], ["tests/test_tax.py"], ["tests/test_tax.py::test_vat"], ["-k", "vat"], ["-m", "money"]):
        ran = project.pytest(*chosen)
        assert ran.code == 0
        assert "1 answered earlier" in ran.output
    assert project.ran == ["test_vat"]


def test_when_testtorrent_why_is_given_the_id_of_an_answered_test_pytest_prints_the_test_s_question_every_dependency_it_consumed_with_its_name_and_digest_one_per_line_and_who_answered_it() -> None:
    """When `--testtorrent-why` is given the id of an answered test, pytest prints the test's question, every dependency it consumed with its name and digest, one per line, and who answered it."""
    pytest.fail("not written")


def test_when_a_test_that_failed_was_skipped_or_failed_as_expected_xfail_is_run_again_over_the_same_facts_it_is_not_executed_and_it_is_reported_and_counted_as_answered_earlier_a_failed_one_with_the_same_report_a_skipped_or_xfail_one_without_being_labelled_skipped_or_xfail_again(project: Project) -> None:
    """When a test that failed, was skipped or failed as expected (`xfail`) is run again over the same facts, it is not executed, and it is reported and counted as answered earlier: a failed one with the same report, a skipped or `xfail` one without being labelled skipped or `xfail` again."""
    tests = (
        "import pytest\n\n\n"
        + project.noting("test_fails", "assert 0, 'wrong rate'")
        + project.noting("test_skips", "pytest.skip('no market')")
        + "@pytest.mark.xfail(reason='known gap')\n"
        + project.noting("test_known", "assert 0")
    )
    project.write("test_tax.py", tests)
    first = project.pytest("-rfsx")
    assert first.code == 1
    for said in ("1 failed", "1 skipped", "1 xfailed", "wrong rate", "no market", "known gap"):
        assert said in first.output, first.output
    again = project.pytest("-rfsx")
    assert again.code == 1
    assert "1 failed (answered earlier), 2 answered earlier" in again.output, again.output
    assert "wrong rate" in again.output, again.output
    assert "skipped" not in again.output and "xfailed" not in again.output, again.output
    assert project.ran == ["test_fails", "test_skips", "test_known"]


def test_when_any_run_ends_its_last_line_states_what_it_computed_how_many_names_it_bound_from_outside_the_root_and_what_it_sent(project: Project) -> None:
    """When any run ends, its last line states what it computed, how many names it bound from outside the root and what it sent."""
    project.write("test_tax.py", project.noting("test_vat"))
    number = r"[\d,]+"
    line = f"testtorrent: computed {number} questions, bound {number} names, sent {number} nodes, {number} requests"
    assert re.fullmatch(line, project.pytest().said[-1])
    again = project.pytest().said[-1]
    assert again == "testtorrent: computed 0 questions, bound 0 names, sent 0 nodes, 3 requests"


def test_when_the_server_cannot_be_reached_or_testtorrent_url_is_not_set_every_test_runs_and_the_last_line_ends_with_not_shared(project: Project) -> None:
    """When the server cannot be reached or `TESTTORRENT_URL` is not set, every test runs and the last line ends with `not shared`."""
    project.write("test_two.py", "def test_one():\n    pass\n\n\ndef test_two():\n    pass\n")
    for url in ("", "http://127.0.0.1:9"):
        ran = project.pytest(TESTTORRENT_URL=url)
        assert ran.code == 0
        assert "2 passed" in ran.output
        assert ran.said[-1].endswith("not shared")


def test_when_every_test_passed_in_this_run_or_an_earlier_one_pytest_exits_with_code_0(project: Project) -> None:
    """When every test passed, in this run or an earlier one, pytest exits with code 0."""
    project.write("test_tax.py", project.noting("test_vat"))
    assert project.pytest().code == 0
    project.write("test_new.py", project.noting("test_new"))
    assert project.pytest().code == 0
    assert project.ran == ["test_vat", "test_new"]


def test_when_any_test_failed_in_this_run_or_an_earlier_one_pytest_exits_with_code_1(project: Project) -> None:
    """When any test failed, in this run or an earlier one, pytest exits with code 1."""
    project.write("test_tax.py", project.noting("test_vat", "assert 0, 'wrong rate'"))
    assert project.pytest().code == 1
    assert project.pytest().code == 1
    assert project.ran == ["test_vat"]


def test_when_nothing_is_left_to_run_pytest_exits_with_code_0_and_does_not_report_that_no_tests_ran(project: Project) -> None:
    """When nothing is left to run, pytest exits with code 0 and does not report that no tests ran."""
    project.write("test_tax.py", project.noting("test_vat"))
    assert project.pytest().code == 0
    ran = project.pytest()
    assert ran.code == 0
    assert "no tests ran" not in ran.output
    assert project.ran == ["test_vat"]


def test_when_pytest_is_run_with_testtorrent_again_every_test_runs_whatever_was_answered_before_and_the_next_run_reports_the_new_answers(project: Project) -> None:
    """When pytest is run with `--testtorrent-again`, every test runs whatever was answered before, and the next run reports the new answers."""
    vat, flag = fails_when(project, "test_vat")
    project.write("test_tax.py", vat)
    assert project.pytest().code == 0
    flag.touch()
    assert project.pytest("--testtorrent-again").code == 1
    ran = project.pytest()
    assert ran.code == 1
    assert "1 failed (answered earlier)" in ran.output
    assert project.ran == ["test_vat", "test_vat"]


def test_when_a_run_starts_its_first_line_counts_as_answered_earlier_every_test_that_already_has_an_answer_whatever_its_verdict_and_as_to_run_every_test_that_has_none(project: Project) -> None:
    """When a run starts, its first line counts as answered earlier every test that already has an answer, whatever its verdict, and as to run every test that has none."""
    project.write("test_tax.py", project.noting("test_vat") + project.noting("test_rate", "assert 0"))
    assert project.pytest().said[0] == "testtorrent: 0 answered earlier, 2 to run, 1 peers"
    project.write("test_new.py", project.noting("test_new"))
    assert project.pytest().said[0] == "testtorrent: 2 answered earlier, 1 to run, 1 peers"


def test_a_test_is_counted_as_answered_earlier_only_when_the_run_did_not_execute_it_or_when_a_peer_has_failed_it_since_the_run_executed_it(project: Project) -> None:
    """A test is counted as answered earlier only when the run did not execute it, or when a peer has failed it since the run executed it."""
    project.write("test_tax.py", project.noting("test_vat"))
    with refusing_one(project.server.url, "/observations/") as relay:
        ran = project.pytest(TESTTORRENT_URL=relay)
    assert "the server refused: 500" in ran.output, ran.output
    assert project.ran == ["test_vat"], ran.output
    assert "1 passed" in ran.output, ran.output
