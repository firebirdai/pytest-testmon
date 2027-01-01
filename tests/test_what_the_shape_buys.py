"""What a person sees of "What the shape buys".

From graph.md, "What the shape buys":

> **Early cut-off.** A test depends on the digest of the function it executed, not on the file.
"""

import pytest
from tests.conftest import Project
from tests.support_c import Gate, background
from tests.support_a import computed, functions, passes, uses


def test_when_many_tests_import_one_module_for_the_first_time_the_last_line_counts_that_import_once_however_many_tests_use_it(project: Project) -> None:
    """When many tests import one module for the first time, the last line counts that import once however many tests use it."""
    project.write("pytest.ini", f"[pytest]\n# {project.marker}\n")
    project.write("pricing.py", functions(project, vat=20))
    for one in "abc":
        tests = project.noting(f"test_{one}1", "assert pricing.vat() == 20")
        tests += project.noting(f"test_{one}2", "assert pricing.vat() == 20")
        project.write(f"test_{one}.py", f"import pricing\n\n\n{tests}")
    # 4 files and the configuration split; 4 imports, that of pricing.py once; 3 discoveries; 6 calls.
    assert computed(passes(project)) == 5 + 4 + 3 + 6


def test_when_another_function_in_the_same_file_is_edited_the_next_run_reports_a_test_that_executed_only_an_unchanged_function_as_answered_earlier(project: Project) -> None:
    """When another function in the same file is edited, the next run reports a test that executed only an unchanged function as answered earlier."""
    project.write("pricing.py", functions(project, vat=20, duty=5))
    project.write("test_vat.py", uses(project, "test_vat", "import pricing", "assert pricing.vat() == 20"))
    project.write("test_duty.py", uses(project, "test_duty", "import pricing", "assert pricing.duty() > 0"))
    passes(project)
    project.write("pricing.py", functions(project, vat=20, duty=6))
    assert "1 answered earlier" in passes(project).output
    assert project.ran == ["test_duty", "test_vat", "test_duty"]


def test_when_a_module_is_only_reformatted_the_next_run_reports_every_test_that_used_it_as_answered_earlier(project: Project) -> None:
    """When a module is only reformatted, the next run reports every test that used it as answered earlier."""
    project.write("pricing.py", f"MARK = {project.marker!r}\nRATES = [1, 2]\ndef vat( amount ):\n    return amount*RATES[0]\n")
    project.write("test_a.py", uses(project, "test_call", "import pricing", "assert pricing.vat(2) == 2"))
    project.write("test_b.py", uses(project, "test_read", "from pricing import RATES", "assert RATES == [1, 2]"))
    passes(project)
    project.write(
        "pricing.py",
        f'# rates\nMARK = "{project.marker}"\n\nRATES = [\n    1,\n    2,\n]\n\n\n'
        "def vat(amount):\n    return amount * RATES[0]  # the first\n",
    )
    assert "2 answered earlier" in passes(project).output
    assert project.ran == ["test_call", "test_read"]


def test_when_two_tests_that_use_one_module_are_run_in_either_order_the_next_run_computes_nothing(project: Project) -> None:
    """When two tests that use one module are run in either order, the next run computes nothing."""
    project.write("pricing.py", functions(project, vat=20))
    project.write("test_a.py", uses(project, "test_a", "", "import pricing\n    assert pricing.vat() == 20"))
    project.write("test_b.py", uses(project, "test_b", "", "import pricing\n    assert pricing.vat() == 20"))
    passes(project, "test_b.py", "test_a.py")
    assert computed(passes(project, "test_a.py", "test_b.py")) == 0
    assert computed(passes(project, "test_b.py", "test_a.py")) == 0
    assert project.ran == ["test_b", "test_a"]


def test_when_a_test_found_an_environment_name_unset_and_the_name_is_then_set_the_next_run_runs_that_test_again(project: Project) -> None:
    """When a test found an environment name unset and the name is then set, the next run runs that test again."""
    looks = f"import os\n    assert os.environ.get('CURRENCY') in (None, 'EUR'), {project.marker!r}"
    project.write("test_a.py", project.noting("test_currency", looks))
    passes(project)
    assert "1 answered earlier" in passes(project).output
    passes(project, CURRENCY="EUR")
    assert project.ran == ["test_currency"] * 2


def test_when_an_environment_name_no_test_looked_for_is_set_the_next_run_reports_every_test_as_answered_earlier(project: Project) -> None:
    """When an environment name no test looked for is set, the next run reports every test as answered earlier."""
    project.write("test_a.py", project.noting("test_one"))
    project.write("test_b.py", project.noting("test_two"))
    passes(project)
    assert "2 answered earlier" in passes(project, CURRENCY="EUR").output
    assert project.ran == ["test_one", "test_two"]


def test_while_a_run_is_still_going_a_second_run_reports_as_answered_earlier_the_tests_without_clean_ups_that_the_first_has_finished(project: Project) -> None:
    """While a run is still going, a second run reports as answered earlier the tests without clean-ups that the first has finished."""
    gate = Gate.beside(project)
    project.write("test_a.py", project.noting("test_done"))
    project.write("test_b.py", gate.test(project, "test_stall"))
    first = background(project)
    gate.reached()
    second = project.copy("other").pytest()
    assert second.code == 0, second.output
    assert second.said[0] == "testtorrent: 1 answered earlier, 1 to run, 1 peers"
    gate.open()
    assert first.result().code == 0
    assert project.ran.count("test_done") == 1
