"""What a person sees of "Questions".

From graph.md, "Questions":

> A question is a rule, a rule version and parameters.
"""

import pytest
from tests.conftest import Project
from tests.support_a import passes


def test_when_what_a_module_does_at_import_changes_every_test_that_imported_it_runs_again_whether_by_an_import_statement_by_importlib_import_module_or_after_it_was_already_loaded(project: Project) -> None:
    """When what a module does at import changes, every test that imported it runs again, whether by an import statement, by `importlib.import_module` or after it was already loaded."""
    project.write("setting.py", f"MARK = {project.marker!r}\nRATE = 1\n")
    project.write("test_a.py", project.noting("test_statement", "import setting"))
    named = "import importlib\n    importlib.import_module('setting')"
    project.write("test_b.py", project.noting("test_function", named))
    project.write("test_c.py", project.noting("test_loaded", "import setting"))
    project.write("test_d.py", project.noting("test_without"))
    passes(project)
    assert "4 answered earlier" in passes(project).output
    project.write("setting.py", f"MARK = {project.marker!r}\nRATE = 2\n")
    assert "1 answered earlier" in passes(project).output
    first = ["test_statement", "test_function", "test_loaded", "test_without"]
    assert project.ran == first + first[:3]


def test_when_two_modules_import_each_other_and_the_body_of_either_changes_the_next_run_runs_the_tests_that_imported_them(project: Project) -> None:
    """When two modules import each other and the body of either changes, the next run runs the tests that imported them."""
    def module(other: str, value: int) -> str:
        """Give the source of a module that imports the other one."""
        return f"MARK = {project.marker!r}\nimport {other}\nVALUE = {value}\n"

    project.write("left.py", module("right", 1))
    project.write("right.py", module("left", 1))
    project.write("test_a.py", project.noting("test_left", "import left"))
    project.write("test_b.py", project.noting("test_right", "import right"))
    passes(project)
    assert "2 answered earlier" in passes(project).output
    project.write("left.py", module("right", 2))
    passes(project)
    assert project.ran == ["test_left", "test_right"] * 2
    project.write("right.py", module("left", 2))
    passes(project)
    assert project.ran == ["test_left", "test_right"] * 3


def test_when_a_test_answered_as_failed_passes_in_a_run_with_testtorrent_again_the_next_run_reports_it_passed() -> None:
    """When a test answered as failed passes in a run with `--testtorrent-again`, the next run reports it passed."""
    pytest.fail("not written")


def test_when_a_conftest_py_that_parametrises_tests_is_added_above_a_test_file_the_next_run_runs_the_new_cases() -> None:
    """When a `conftest.py` that parametrises tests is added above a test file, the next run runs the new cases."""
    pytest.fail("not written")


def test_when_a_collection_setting_such_as_python_functions_changes_the_next_run_collects_again_and_runs_any_test_that_was_not_collected_before() -> None:
    """When a collection setting such as `python_functions` changes, the next run collects again and runs any test that was not collected before."""
    pytest.fail("not written")


def test_when_a_run_filtered_with_k_was_the_first_to_collect_a_file_a_later_unfiltered_run_still_runs_every_other_test_in_it() -> None:
    """When a run filtered with `-k` was the first to collect a file, a later unfiltered run still runs every other test in it."""
    pytest.fail("not written")


def test_when_a_case_is_added_to_a_parametrised_test_the_next_run_runs_only_the_new_case() -> None:
    """When a case is added to a parametrised test, the next run runs only the new case."""
    pytest.fail("not written")
