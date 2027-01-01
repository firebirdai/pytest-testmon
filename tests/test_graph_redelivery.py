"""A result is kept and sent again until the service has it."""

import pytest

pytest_plugins = ("pytester", "tests.graph_project")


@pytest.mark.parametrize("failure", ["gone", "503"])
@pytest.mark.parametrize("request_name", ["attempts", "exchanges", "observations"])
def test_a_failure_is_published_after_the_service_comes_back(
    project, request_name, failure
):
    url = project.service.url
    project.write("pytest.ini", f"[pytest]\ntmnet_url = {url}\n")
    project.write("test_a.py", "def test_bad():\n    assert False\n")
    nth = 2 if request_name == "exchanges" else 1
    project.service.outage = (request_name, nth, failure)
    project.service.recovers_after = 12

    assert project.run() == (pytest.ExitCode.TESTS_FAILED, 0)

    assert [verdict for verdict, _ in project.service.decisions.values()].count(
        "fail"
    ) == 1
