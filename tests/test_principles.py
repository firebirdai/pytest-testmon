"""What a person sees of "Principles".

From graph.md, "Principles":

> Each principle is followed by what it forbids, because that is how it is used.
"""

import pytest
from tests.conftest import Project
from tests.support_c import dies_once, fails_when


def test_when_another_directory_holds_the_same_inputs_its_run_reports_the_same_answers_without_running_the_tests() -> None:
    """When another directory holds the same inputs, its run reports the same answers without running the tests."""
    pytest.fail("not written")


def test_when_a_newer_run_has_failed_a_test_that_an_older_run_passed_over_the_same_facts_the_next_run_reports_it_failed(project: Project) -> None:
    """When a newer run has failed a test that an older run passed over the same facts, the next run reports it failed."""
    vat, flag = fails_when(project, "test_vat")
    project.write("test_tax.py", vat)
    assert project.pytest().code == 0
    flag.touch()
    assert project.copy("newer").pytest("--testtorrent-again").code == 1
    ran = project.pytest()
    assert ran.code == 1
    assert "1 failed (answered earlier)" in ran.output
    assert "wrong rate" in ran.output


def test_when_one_peer_of_a_run_is_killed_the_remaining_peers_answer_every_test_and_the_run_exits_with_the_tests_own_code(project: Project) -> None:
    """When one peer of a run is killed, the remaining peers answer every test and the run exits with the tests' own code."""
    others = "".join(project.noting(f"test_{n}") for n in range(6))
    project.write("test_many.py", dies_once(project, "test_killed") + others)
    ran = project.pytest("--testtorrent-peers", "3")
    assert ran.code == 0, ran.output
    assert "7 passed" in ran.output
    assert set(project.ran) == {"test_killed", *(f"test_{n}" for n in range(6))}
