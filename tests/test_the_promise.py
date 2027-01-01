"""What a person sees of "The promise".

From README.md, "The promise":

> Adding another hundred pull requests whose code mostly overlaps costs about the sum of what is distinct in them.
"""

import pytest
from tests.conftest import Project
from tests.support_c import Gate, background, dies_once, numbers, together


def test_when_anyone_in_any_pull_request_has_already_answered_the_same_question_over_the_same_facts_your_run_reports_that_answer_and_does_not_run_the_test(project: Project) -> None:
    """When anyone, in any pull request, has already answered the same question over the same facts, your run reports that answer and does not run the test."""
    project.write("test_tax.py", project.noting("test_vat"))
    assert project.pytest().code == 0
    other = project.copy("other")
    ran = other.pytest()
    assert ran.code == 0
    assert "1 answered earlier" in ran.output
    assert project.ran == ["test_vat"]


def test_when_an_unchanged_suite_that_has_grown_tenfold_with_passing_tests_is_run_again_the_last_line_shows_the_same_number_of_requests(project: Project) -> None:
    """When an unchanged suite that has grown tenfold with passing tests is run again, the last line shows the same number of requests."""
    requests = []
    for size in (2, 20):
        project.write("test_many.py", "".join(f"def test_{n}():\n    pass\n\n\n" for n in range(size)))
        assert project.pytest().code == 0
        requests.append(project.pytest().said[-1].rsplit(", ", 1)[1])
    assert requests[0] == requests[1]


def test_when_a_fact_a_test_observed_differs_from_every_earlier_answer_the_next_run_runs_that_test_instead_of_reporting_it_answered_earlier_the_limits_of_observation_docs_graph_md_limits_of_observation_say_what_is_not_observed() -> None:
    """When a fact a test observed differs from every earlier answer, the next run runs that test instead of reporting it answered earlier; the [limits of observation](docs/graph.md#limits-of-observation) say what is not observed."""
    pytest.fail("not written")


def test_each_call_s_answer_is_published_when_the_call_ends_when_a_run_is_killed_after_some_of_its_tests_have_finished_the_next_run_reports_those_tests_as_answered_earlier(project: Project) -> None:
    """Each call's answer is published when the call ends. When a run is killed after some of its tests have finished, the next run reports those tests as answered earlier."""
    project.write("test_tax.py", project.noting("test_vat") + dies_once(project, "test_killed"))
    assert project.pytest().code != 0
    ran = project.pytest()
    assert ran.code == 0, ran.output
    assert "1 answered earlier" in ran.output
    assert project.ran == ["test_vat", "test_killed", "test_killed"]


def test_when_a_peer_answers_a_test_that_a_run_has_not_yet_started_the_run_does_not_run_it_and_reports_the_peer_s_answer(project: Project) -> None:
    """When a peer answers a test that a run has not yet started, the run does not run it and reports the peer's answer."""
    gate = Gate.beside(project)
    project.write("test_a.py", gate.test(project, "test_stall"))
    project.write("test_b.py", project.noting("test_vat"))
    first = background(project)
    gate.reached()
    assert project.copy("other").pytest("test_b.py").code == 0
    gate.open()
    ran = first.result()
    assert ran.code == 0, ran.output
    assert "1 passed, 1 answered earlier" in ran.output
    assert project.ran == ["test_stall", "test_vat"]


def test_when_four_pull_requests_that_each_change_a_different_function_run_at_the_same_time_the_sum_of_their_last_lines_counts_each_distinct_question_once_apart_from_the_duplicates_a_busy_worker_is_allowed_and_not_once_for_each_pull_request(project: Project) -> None:
    """When four pull requests that each change a different function run at the same time, the sum of their last lines counts each distinct question once, apart from the duplicates a busy worker is allowed, and not once for each pull request."""
    def functions(changed: int | None) -> str:
        """Give four functions, one of them changed."""
        return "".join(f"def f{n}():\n    return {n + 10 if n == changed else n}\n\n\n" for n in range(4))

    project.write("shop.py", functions(None))
    project.write(
        "test_shop.py",
        "import shop\n\n\n" + "".join(project.noting(f"test_{n}", f"assert shop.f{n}() >= 0") for n in range(4)),
    )
    first = numbers(project.pytest())
    branches = [project.copy(f"branch{n}") for n in range(4)]
    for number, branch in enumerate(branches):
        branch.write("shop.py", functions(number))
    runs = together(*branches)
    assert [run.code for run in runs] == [0, 0, 0, 0]
    assert sorted(project.ran[4:]) == ["test_0", "test_1", "test_2", "test_3"]
    assert sum(numbers(run)["computed"] for run in runs) < 4 * first["computed"]
