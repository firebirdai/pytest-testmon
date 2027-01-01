"""What a person sees of "Limits of observation".

From graph.md, "Limits of observation":

> These are places where a read is not seen, or a verdict is not judged again.
"""

import pytest
from tests.conftest import Project
from tests.support_a import passes, uses
from tests.support_b import appending, session_fixture


def test_when_a_file_that_a_test_only_looked_for_with_os_path_exists_appears_the_next_run_runs_that_test_again(project: Project) -> None:
    """When a file that a test only looked for with `os.path.exists` appears, the next run runs that test again."""
    looks = f"import os\n    assert {project.marker!r}\n    os.path.exists('flags/on')"
    project.write("flags/other", "")
    project.write("test_a.py", project.noting("test_flag", looks))
    passes(project)
    assert "1 answered earlier" in passes(project).output
    project.write("flags/on", "")
    passes(project)
    assert project.ran == ["test_flag"] * 2


def test_when_what_a_memoised_value_was_computed_from_changes_the_next_run_runs_every_test_that_was_given_the_value_not_only_the_one_that_computed_it(project: Project) -> None:
    """When what a memoised value was computed from changes, the next run runs every test that was given the value, not only the one that computed it."""
    project.write("rate.txt", "1")
    project.write(
        "rates.py",
        f"import functools\n\nMARK = {project.marker!r}\n\n\n@functools.lru_cache\ndef rate():\n"
        "    with open('rate.txt') as file:\n        return file.read()\n",
    )
    project.write("test_a.py", uses(project, "test_first", "from rates import rate", "assert rate()"))
    project.write("test_b.py", uses(project, "test_second", "from rates import rate", "assert rate()"))
    passes(project)
    assert "2 answered earlier" in passes(project).output
    project.write("rate.txt", "2")
    passes(project)
    assert project.ran == ["test_first", "test_second"] * 2


def test_when_a_test_is_still_reported_passed_from_a_project_s_own_module_level_cache_although_it_would_now_fail_alone_a_run_with_testtorrent_again_that_selects_it_alone_reports_it_failed_and_the_next_ordinary_run_reports_it_failed(project: Project) -> None:
    """When a test is still reported passed from a project's own module-level cache although it would now fail alone, a run with `--testtorrent-again` that selects it alone reports it failed, and the next ordinary run reports it failed."""
    project.write("rate.txt", "1")
    project.write(
        "rates.py",
        f"MARK = {project.marker!r}\nCACHE = {{}}\n\n\ndef rate():\n    if 'rate' not in CACHE:\n"
        "        with open('rate.txt') as file:\n            CACHE['rate'] = file.read()\n"
        "    return CACHE['rate']\n",
    )
    project.write("test_a.py", uses(project, "test_first", "from rates import rate", "assert rate()"))
    project.write("test_b.py", uses(project, "test_second", "from rates import rate", "assert rate() == '1'"))
    passes(project)
    project.write("rate.txt", "2")
    assert "1 answered earlier" in passes(project).output
    assert project.ran == ["test_first", "test_second", "test_first"]
    alone = project.pytest("--testtorrent-again", "test_b.py")
    assert alone.code == 1, alone.output
    assert "1 failed" in alone.output
    later = project.pytest()
    assert later.code == 1, later.output
    assert "1 failed (answered earlier)" in later.output


def test_when_a_finaliser_that_judges_all_calls_together_has_passed_on_only_the_changed_calls_although_all_of_them_would_fail_it_a_run_of_all_of_them_with_testtorrent_again_reports_them_failed_and_the_next_ordinary_run_reports_them_failed(project: Project) -> None:
    """When a finaliser that judges all calls together has passed on only the changed calls although all of them would fail it, a run of all of them with `--testtorrent-again` reports them failed, and the next ordinary run reports them failed."""
    project.write("conftest.py", session_fixture(project, "assert sum(map(int, calls)) <= 10, 'over budget'"))
    project.write("test_tax.py", "".join(appending(project, name) for name in "abc"))
    for name in "abc":
        project.write(f"{name}.txt", "1")
    assert project.pytest().code == 0
    project.write("a.txt", "9")
    assert project.pytest().code == 0
    for arguments in (["--testtorrent-again"], []):
        ran = project.pytest(*arguments)
        assert ran.code == 1
        assert "over budget" in ran.output
        assert ("3 errors" if arguments else "3 failed (answered earlier)") in ran.output
    assert project.ran.count("a") == 3


def test_when_only_columns_differs_between_two_runs_and_no_test_read_it_the_second_run_reports_every_test_as_answered_earlier(project: Project) -> None:
    """When only `COLUMNS` differs between two runs and no test read it, the second run reports every test as answered earlier."""
    project.write("test_a.py", project.noting("test_one", f"assert {project.marker!r}"))
    passes(project, COLUMNS="80")
    assert "1 answered earlier" in passes(project, COLUMNS="132").output
    assert project.ran == ["test_one"]
