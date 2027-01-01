"""What a person sees of "what it costs".

From costs.md, "What it costs":

> Work follows the change. It never follows the size of the suite, the number of pull requests or the age of the history.
"""

import shutil
import uuid

import pytest
from tests.support_b import appending, session_fixture
from tests.conftest import Project
from tests.support_c import numbers, together
from tests.support_a import computed, functions, passes, uses


def test_when_two_runs_start_together_on_an_empty_project_the_sum_of_their_last_lines_counts_no_question_and_no_node_twice_apart_from_the_duplicates_a_busy_worker_is_allowed(project: Project) -> None:
    """When two runs start together on an empty project, the sum of their last lines counts no question and no node twice, apart from the duplicates a busy worker is allowed."""
    text = "".join(project.noting(f"test_{n}", "import time\n    time.sleep(0.5)") for n in range(8))
    alone = Project(project.path.parent / "alone", project.server, uuid.uuid4().hex)
    alone.path.mkdir()
    alone.write("pytest.ini", "[pytest]\n")
    alone.write("test_many.py", text)
    single = numbers(alone.pytest())
    project.write("test_many.py", text)
    runs = together(project, project.copy("other"))
    assert [run.code for run in runs] == [0, 0]
    both = [numbers(run) for run in runs]
    # costs.md: the split, the discovery, the first test and the last.
    assert sum(one["computed"] for one in both) <= single["computed"] + 4, both
    assert sum(one["nodes"] for one in both) < 2 * single["nodes"], both


def test_when_a_directory_whose_every_test_passed_is_run_again_with_3_outside_names_the_last_line_is_exactly_testtorrent_computed_0_questions_bound_3_names_sent_6_nodes_8_requests(project: Project) -> None:
    """When a directory whose every test passed is run again with 3 outside names, the last line is exactly `testtorrent: computed 0 questions, bound 3 names, sent 6 nodes, 8 requests`."""
    project.write("test_names.py", "import os\n\nimport pytest\n\n\ndef test_env():\n    assert os.environ.get('CURRENCY') is None\n\n\ndef test_package():\n    assert pytest.__version__\n")
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    project.write("test_file.py", "from pathlib import Path\n\n\ndef test_file():\n    assert Path('local.txt').read_text() == 'x'\n")
    project.write("local.txt", "x")
    assert project.pytest().code == 0
    ran = project.pytest()
    assert ran.said[-1] == "testtorrent: computed 0 questions, bound 3 names, sent 6 nodes, 8 requests"


def test_when_env_example_txt_is_copied_to_a_left_out_env_that_a_test_reads_and_the_suite_is_run_twice_the_second_run_computes_0_questions(project: Project) -> None:
    """When `env_example.txt` is copied to a left-out `.env` that a test reads and the suite is run twice, the second run computes 0 questions."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = .env\n")
    project.write("env_example.txt", "RATE=2\n")
    project.write("test_env.py", project.noting("test_rate", "assert open('.env').read() == 'RATE=2\\n'"))
    shutil.copy(project.path / "env_example.txt", project.path / ".env")
    assert project.pytest().code == 0
    ran = project.pytest()
    assert ran.code == 0
    assert numbers(ran)["computed"] == 0
    assert project.ran == ["test_rate"]


def test_when_one_function_is_edited_and_the_suite_is_run_the_last_line_counts_one_split_and_the_calls_of_the_tests_that_execute_it(project: Project) -> None:
    """When one function is edited and the suite is run, the last line counts one split and the calls of the tests that execute it."""
    project.write("pricing.py", functions(project, vat=20, duty=5))
    project.write("test_vat.py", uses(project, "test_vat", "import pricing", "assert pricing.vat()"))
    project.write("test_more.py", uses(project, "test_more", "import pricing", "assert pricing.vat() > 1"))
    project.write("test_duty.py", uses(project, "test_duty", "import pricing", "assert pricing.duty()"))
    passes(project)
    project.write("pricing.py", functions(project, vat=21, duty=5))
    # One split, and the calls of the two tests that execute the function; no run answers a verdict.
    assert computed(passes(project)) == 1 + 2
    assert project.ran == ["test_duty", "test_more", "test_vat", "test_more", "test_vat"]


def test_when_one_function_of_a_file_is_edited_the_run_reports_a_test_that_executes_only_the_other_names_in_that_file_as_answered_earlier(project: Project) -> None:
    """When one function of a file is edited, the run reports a test that executes only the other names in that file as answered earlier."""
    project.write("pricing.py", functions(project, vat=20, duty=5))
    project.write("test_vat.py", uses(project, "test_vat", "import pricing", "assert pricing.vat()"))
    project.write("test_more.py", uses(project, "test_more", "import pricing", "assert pricing.vat() > 1"))
    project.write("test_duty.py", uses(project, "test_duty", "import pricing", "assert pricing.duty()"))
    passes(project)
    project.write("pricing.py", functions(project, vat=21, duty=5))
    assert "1 answered earlier" in passes(project).output
    assert project.ran.count("test_duty") == 1


def test_when_a_file_that_a_module_reads_as_it_is_imported_is_changed_the_last_line_counts_that_import_and_its_consumers_and_every_other_test_is_answered_earlier(project: Project) -> None:
    """When a file that a module reads as it is imported is changed, the last line counts that import and its consumers, and every other test is answered earlier."""
    project.write("rate.txt", "1")
    project.write("rates.py", f"MARK = {project.marker!r}\nwith open('rate.txt') as file:\n    RATE = file.read()\n")
    project.write("test_a.py", uses(project, "test_uses", "from rates import RATE", "assert RATE"))
    project.write("test_b.py", project.noting("test_other"))
    passes(project)
    project.write("rate.txt", "2")
    run = passes(project)
    # The import that read the file, the import above it, the discovery and the call that consume them.
    assert computed(run) == 4
    assert "1 answered earlier" in run.output
    assert project.ran == ["test_uses", "test_other", "test_uses"]


def test_when_one_installed_distribution_is_upgraded_only_the_tests_that_loaded_it_run_and_the_last_line_counts_them(project: Project) -> None:
    """When one installed distribution is upgraded, only the tests that loaded it run and the last line counts them."""
    site = project.path.parent / "site-packages"

    def install(version: str) -> None:
        """Install one version of the distribution in the project's environment."""
        for old in site.glob("rates-*.dist-info"):
            shutil.rmtree(old)
        files = {
            "rates/__init__.py": f"VERSION = '{version}'\n",
            f"rates-{version}.dist-info/METADATA": f"Metadata-Version: 2.1\nName: rates\nVersion: {version}\n",
            f"rates-{version}.dist-info/top_level.txt": "rates\n",
            f"rates-{version}.dist-info/RECORD": f"rates/__init__.py,sha256={version},1\n",
        }
        for name, text in files.items():
            (site / name).parent.mkdir(parents=True, exist_ok=True)
            (site / name).write_text(text)

    install("1.0")
    project.write("test_a.py", uses(project, "test_uses", "import rates", "assert rates.VERSION"))
    project.write("test_b.py", project.noting("test_other"))
    passes(project, PYTHONPATH=str(site))
    assert "2 answered earlier" in passes(project, PYTHONPATH=str(site)).output
    install("1.1")
    run = passes(project, PYTHONPATH=str(site))
    assert project.ran == ["test_uses", "test_other", "test_uses"]
    assert "bound 1 names" in run.said[-1]


def test_when_a_run_is_killed_after_its_calls_end_and_before_its_session_fixture_s_clean_up_and_the_suite_is_run_again_the_last_line_counts_those_calls_the_set_up_and_the_clean_up(project: Project) -> None:
    """When a run is killed after its calls end and before its session fixture's clean-up and the suite is run again, the last line counts those calls, the set-up and the clean-up."""
    kill = str(project.path.parent / "kill")
    conftest = session_fixture(project, f"if os.path.exists({kill!r}): os._exit(9)")
    project.write("conftest.py", "import os\n\n" + conftest)
    project.write("test_tax.py", appending(project, "a") + appending(project, "b"))
    project.write("a.txt", "1")
    project.write("b.txt", "2")
    (project.path.parent / "kill").touch()
    assert project.pytest().code == 9
    (project.path.parent / "kill").unlink()
    ran = project.pytest()
    assert ran.code == 0
    assert project.ran == ["up", "a", "b", "down"] * 2
    assert ran.said[-1].startswith("testtorrent: computed 4 questions, ")


def test_when_one_test_is_added_to_a_file_the_last_line_counts_one_split_one_discovery_and_the_new_call_and_no_other_test_runs(project: Project) -> None:
    """When one test is added to a file, the last line counts one split, one discovery and the new call, and no other test runs."""
    first = project.noting("test_first", f"assert {project.marker!r}")
    project.write("test_a.py", first)
    project.write("test_b.py", project.noting("test_other"))
    passes(project)
    project.write("test_a.py", first + project.noting("test_second"))
    # One split, one discovery and the new call; no run answers a verdict.
    assert computed(passes(project)) == 3
    assert project.ran == ["test_first", "test_other", "test_second"]


def test_when_ten_times_as_much_unrelated_work_has_been_run_in_the_project_and_the_same_directory_is_run_again_its_last_line_equals_that_of_an_unchanged_run(project: Project) -> None:
    """When ten times as much unrelated work has been run in the project and the same directory is run again, its last line equals that of an unchanged run."""
    def unrelated(number: int) -> None:
        """Run one test of another project's files."""
        other = Project(project.path.parent / f"unrelated{number}", project.server, uuid.uuid4().hex)
        other.path.mkdir()
        other.write("pytest.ini", "[pytest]\n")
        other.write("test_other.py", "def test_other():\n    pass\n")
        assert other.pytest().code == 0

    project.write("test_tax.py", project.noting("test_vat"))
    assert project.pytest().code == 0
    before = project.pytest().said[-1]
    for number in range(10):
        unrelated(number)
    assert project.pytest().said[-1] == before
