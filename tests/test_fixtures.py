"""What a person sees of "Fixtures".

From graph.md, "Fixtures":

> **It judges only what it covers.** It satisfies or fails a test only if `covers` holds that test's call. One that judged nothing satisfies nothing.
"""

import pytest
from tests.conftest import Project
from tests.support_b import appending, note, session_fixture


def test_when_the_clean_up_of_a_fixture_that_a_test_requested_fails_whether_the_test_named_it_another_fixture_did_or_it_is_automatic_the_run_reports_that_test_failed(project: Project) -> None:
    """When the clean-up of a fixture that a test requested fails, whether the test named it, another fixture did or it is automatic, the run reports that test failed."""
    broken = "@pytest.fixture{0}\ndef {1}({2}):\n    yield\n    raise RuntimeError('left open')\n"
    project.write("test_named.py", "import pytest\n\n\n" + broken.format("", "pool", "") + "\n\ndef test_named(pool):\n    pass\n")
    holder = "\n\n@pytest.fixture\ndef holder(pool):\n    pass\n\n\ndef test_through(holder):\n    pass\n"
    project.write("test_through.py", "import pytest\n\n\n" + broken.format("", "pool", "") + holder)
    project.write("test_automatic.py", "import pytest\n\n\n" + broken.format("(autouse=True)", "pool", "") + "\n\ndef test_automatic():\n    pass\n")
    first = project.pytest()
    assert first.code == 1
    for name in ("test_named", "test_through", "test_automatic"):
        assert f"ERROR at teardown of {name}" in first.output
    again = project.pytest()
    assert again.code == 1
    assert "3 failed (answered earlier)" in again.output


def test_when_one_test_under_a_fixture_runs_again_the_fixture_s_set_up_and_clean_up_run_too(project: Project) -> None:
    """When one test under a fixture runs again, the fixture's set-up and clean-up run too."""
    project.write("conftest.py", session_fixture(project))
    project.write("test_tax.py", appending(project, "a") + appending(project, "b"))
    project.write("a.txt", "1")
    project.write("b.txt", "2")
    assert project.pytest().code == 0
    assert project.ran == ["up", "a", "b", "down"]
    project.write("b.txt", "3")
    assert project.pytest().code == 0
    assert project.ran == ["up", "a", "b", "down", "up", "b", "down"]


def test_when_no_test_under_a_fixture_runs_neither_its_set_up_nor_its_clean_up_runs(project: Project) -> None:
    """When no test under a fixture runs, neither its set-up nor its clean-up runs."""
    project.write("conftest.py", session_fixture(project))
    project.write("test_tax.py", appending(project, "a"))
    other = f"def test_other():\n    {note(project, 'other')}\n    with open('other.txt') as data: data.read()\n"
    project.write("test_other.py", other)
    project.write("a.txt", "1")
    project.write("other.txt", "1")
    assert project.pytest().code == 0
    assert sorted(project.ran) == ["a", "down", "other", "up"]
    before = project.ran
    assert project.pytest().code == 0
    assert project.ran == before
    project.write("other.txt", "2")
    assert project.pytest().code == 0
    assert project.ran == [*before, "other"]


def test_when_a_fixture_s_clean_up_fails_in_a_run_where_only_one_of_its_tests_ran_the_run_reports_only_that_test_newly_failed_by_it(project: Project) -> None:
    """When a fixture's clean-up fails in a run where only one of its tests ran, the run reports only that test newly failed by it."""
    project.write("conftest.py", session_fixture(project, "assert 'leak' not in calls"))
    project.write("test_tax.py", appending(project, "a") + appending(project, "b"))
    project.write("a.txt", "ok")
    project.write("b.txt", "ok")
    assert project.pytest().code == 0
    project.write("b.txt", "leak")
    ran = project.pytest()
    assert ran.code == 1
    assert "ERROR at teardown of test_b" in ran.output
    assert "test_a" not in ran.output
    again = project.pytest()
    assert "1 passed" not in again.output
    assert "1 failed (answered earlier)" in again.output
    assert "1 answered earlier" in again.output
    assert project.ran.count("a") == 1


def test_when_a_clean_up_failed_a_test_and_a_later_run_of_the_fixture_s_other_tests_passes_the_next_run_still_reports_that_test_failed(project: Project) -> None:
    """When a clean-up failed a test and a later run of the fixture's other tests passes, the next run still reports that test failed."""
    project.write("conftest.py", session_fixture(project, "assert 'leak' not in calls"))
    project.write("test_tax.py", appending(project, "a") + appending(project, "b"))
    project.write("a.txt", "leak")
    project.write("b.txt", "ok")
    assert project.pytest("-k", "test_a").code == 1
    assert project.pytest("-k", "test_b").code == 0
    ran = project.pytest()
    assert ran.code == 1
    assert "1 failed (answered earlier)" in ran.output
    assert "1 answered earlier" in ran.output
    assert project.ran.count("a") == 1


def test_when_one_test_under_a_session_fixture_changes_the_next_run_runs_that_test_and_the_fixture_s_set_up_and_clean_up_and_none_of_the_unchanged_tests(project: Project) -> None:
    """When one test under a session fixture changes, the next run runs that test and the fixture's set-up and clean-up, and none of the unchanged tests."""
    project.write("conftest.py", session_fixture(project))
    project.write("test_a.py", appending(project, "a"))
    project.write("test_b.py", appending(project, "b"))
    project.write("a.txt", "1")
    project.write("b.txt", "2")
    assert project.pytest().code == 0
    before = project.ran
    project.write("test_b.py", appending(project, "b").replace("seen.append(data.read())", "seen.append(data.read() * 2)"))
    assert project.pytest().code == 0
    assert project.ran == [*before, "up", "b", "down"]


def test_when_a_fixture_s_set_up_fails_the_tests_that_require_it_are_not_run_are_reported_failed_and_show_the_set_up_s_report(project: Project) -> None:
    """When a fixture's set-up fails, the tests that require it are not run, are reported failed and show the set-up's report."""
    conftest = f"import pytest\n\n\n@pytest.fixture(scope='session')\ndef db():\n    {note(project, 'up')}\n    raise RuntimeError('no database')\n"
    project.write("conftest.py", conftest)
    project.write("test_tax.py", "".join(f"def test_{name}(db):\n    {note(project, name)}\n\n\n" for name in ("a", "b")))
    ran = project.pytest()
    assert ran.code == 1
    assert project.ran == ["up"]
    assert "2 errors" in ran.output
    assert "RuntimeError: no database" in ran.output


def test_when_a_test_requests_a_fixture_with_request_getfixturevalue_and_that_fixture_s_clean_up_fails_the_run_reports_the_test_failed_also_in_a_later_run_that_reuses_its_call(project: Project) -> None:
    """When a test requests a fixture with `request.getfixturevalue` and that fixture's clean-up fails, the run reports the test failed, also in a later run that reuses its call."""
    conftest = "import pytest\n\n\n@pytest.fixture\ndef pool():\n    yield\n    raise RuntimeError('left open')\n"
    project.write("conftest.py", conftest)
    project.write("test_tax.py", f"def test_late(request):\n    {note(project, 'late')}\n    request.getfixturevalue('pool')\n")
    first = project.pytest()
    assert first.code == 1
    assert "ERROR at teardown of test_late" in first.output
    again = project.pytest()
    assert again.code == 1
    assert "1 failed (answered earlier)" in again.output
    assert project.ran == ["late"]


def test_when_a_run_repeats_a_failed_set_up_over_the_same_facts_it_reports_the_tests_that_require_it_failed_without_running_the_set_up(project: Project) -> None:
    """When a run repeats a failed set-up over the same facts, it reports the tests that require it failed without running the set-up."""
    conftest = f"import pytest\n\n\n@pytest.fixture(scope='session')\ndef db():\n    {note(project, 'up')}\n    raise RuntimeError('no database')\n"
    project.write("conftest.py", conftest)
    project.write("test_tax.py", "".join(f"def test_{name}(db):\n    {note(project, name)}\n\n\n" for name in ("a", "b")))
    assert project.pytest().code == 1
    again = project.pytest()
    assert again.code == 1
    assert "2 failed (answered earlier)" in again.output
    assert "RuntimeError: no database" in again.output
    assert project.ran == ["up"]
