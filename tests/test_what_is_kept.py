"""What a person sees of "What is kept".

From graph.md, "What is kept":

> Storage follows reachability, the same way work follows the change.
"""

import pytest


def test_when_a_test_was_last_run_more_than_14_days_ago_and_a_kept_run_still_reaches_its_answer_the_next_run_reports_it_as_answered_earlier() -> None:
    """When a test was last run more than 14 days ago and a kept run still reaches its answer, the next run reports it as answered earlier."""
    pytest.fail("not written")


def test_when_14_days_and_a_removal_pass_have_gone_by_since_the_only_run_of_a_pull_request_s_own_test_a_new_run_of_it_runs_the_test_again() -> None:
    """When 14 days and a removal pass have gone by since the only run of a pull request's own test, a new run of it runs the test again."""
    pytest.fail("not written")


def test_when_a_run_has_been_killed_and_silent_for_more_than_24_hours_a_new_run_still_reports_as_answered_earlier_the_tests_it_had_finished() -> None:
    """When a run has been killed and silent for more than 24 hours, a new run still reports as answered earlier the tests it had finished."""
    pytest.fail("not written")


def test_when_the_run_of_a_closed_pull_request_is_repeated_within_14_days_it_computes_nothing() -> None:
    """When the run of a closed pull request is repeated within 14 days, it computes nothing."""
    pytest.fail("not written")
