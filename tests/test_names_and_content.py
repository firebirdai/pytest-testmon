"""What a person sees of "Names and content".

From graph.md, "Names and content":

> The **root** is the directory the suite runs in, as it is on disk when the run starts: a tree of paths and content.
"""

import pytest

from tests.conftest import Project
from tests.support_c import numbers
from tests.support_a import passes


def test_when_a_test_found_a_file_missing_and_the_file_then_appears_left_out_or_not_the_next_run_runs_the_test_again(project: Project) -> None:
    """When a test found a file missing and the file then appears, left out or not, the next run runs the test again."""
    looks = "try:\n        open({!r}).close()\n    except FileNotFoundError:\n        pass"
    project.write("test_a.py", project.noting("test_tracked", looks.format("flag.txt")))
    project.write("test_b.py", project.noting("test_untracked", looks.format("local.txt")))
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    assert project.pytest().code == 0
    project.write("flag.txt", "here")
    project.write("local.txt", "here")
    assert project.pytest().code == 0
    assert project.ran == ["test_tracked", "test_untracked"] * 2


def test_when_a_file_a_test_read_is_deleted_the_next_run_runs_that_test_again(project: Project) -> None:
    """When a file a test read is deleted, the next run runs that test again."""
    project.write("data.txt", "1")
    project.write("test_a.py", project.noting("test_data", "import os\n    os.path.exists('data.txt') and open('data.txt').close()"))
    assert project.pytest().code == 0
    (project.path / "data.txt").unlink()
    assert project.pytest().code == 0
    assert project.ran == ["test_data"] * 2


def test_when_a_file_appears_in_or_disappears_from_a_directory_a_test_listed_the_next_run_runs_that_test_again(project: Project) -> None:
    """When a file appears in or disappears from a directory a test listed, the next run runs that test again."""
    project.write("things/one.txt", "1")
    project.write("test_a.py", project.noting("test_list", "import os\n    os.listdir('things')"))
    assert project.pytest().code == 0
    project.write("things/two.txt", "2")
    assert project.pytest().code == 0
    (project.path / "things/two.txt").unlink()
    project.write("things/three.txt", "3")
    assert project.pytest().code == 0
    assert project.ran == ["test_list"] * 3


def test_when_only_git_pycache_or_pytest_cache_appears_in_a_listed_directory_the_next_run_reports_the_test_as_answered_earlier(project: Project) -> None:
    """When only `.git`, `__pycache__` or `.pytest_cache` appears in a listed directory, the next run reports the test as answered earlier."""
    project.write("things/one.txt", "1")
    project.write("test_a.py", project.noting("test_list", "import os\n    os.listdir('things')"))
    assert project.pytest().code == 0
    project.write("things/two.txt", "2")
    assert project.pytest().code == 0
    for own in (".git", "__pycache__", ".pytest_cache"):
        (project.path / "things" / own).mkdir()
    assert "1 answered earlier" in project.pytest().output
    assert project.ran == ["test_list"] * 2


def test_when_any_line_of_a_left_out_file_a_test_read_changes_the_next_run_runs_that_test_again(project: Project) -> None:
    """When any line of a left-out file a test read changes, the next run runs that test again."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    project.write("test_a.py", project.noting("test_local", "open('local.txt').read()"))
    project.write("local.txt", "one\ntwo\n")
    assert project.pytest().code == 0
    assert "1 answered earlier" in project.pytest().output
    project.write("local.txt", "one\nother\n")
    assert project.pytest().code == 0
    assert project.ran == ["test_local"] * 2


def test_when_a_key_a_test_did_not_read_changes_in_a_configuration_file_it_read_by_key_the_next_run_reports_the_test_as_answered_earlier(project: Project) -> None:
    """When a key a test did not read changes in a configuration file it read by key, the next run reports the test as answered earlier."""
    project.write("app.toml", "rate = 1\nname = 'a'\n")
    project.write("test_a.py", project.noting("test_rate", "import tomllib\n    assert tomllib.load(open('app.toml', 'rb'))['rate'] == 1"))
    assert project.pytest().code == 0
    project.write("app.toml", "rate = 1\nname = 'b'\n")
    assert "1 answered earlier" in project.pytest().output
    assert project.ran == ["test_rate"]


def test_when_any_byte_changes_in_another_data_file_a_test_read_the_next_run_runs_that_test_again(project: Project) -> None:
    """When any byte changes in another data file a test read, the next run runs that test again."""
    project.write("data.csv", "a,1\n")
    project.write("test_a.py", project.noting("test_data", "open('data.csv').read()"))
    assert project.pytest().code == 0
    assert "1 answered earlier" in project.pytest().output
    project.write("data.csv", "a,2\n")
    assert project.pytest().code == 0
    assert project.ran == ["test_data"] * 2


def test_when_a_test_looks_for_a_file_its_directory_does_not_name_the_run_binds_nothing_for_it_and_when_the_file_later_appears_the_next_run_runs_the_test_again() -> None:
    """When a test looks for a file its directory does not name, the run binds nothing for it, and when the file later appears the next run runs the test again."""
    pytest.fail("not written")


def test_when_a_test_reads_a_left_out_file_the_run_binds_it_and_counts_it_in_the_last_line_and_when_its_content_changes_the_next_run_runs_the_test_again(project: Project) -> None:
    """When a test reads a left-out file, the run binds it and counts it in the last line, and when its content changes the next run runs the test again."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    project.write("test_a.py", project.noting("test_local", "open('local.txt').read()"))
    project.write("local.txt", "one")
    ran = project.pytest()
    assert ran.code == 0
    assert numbers(ran)["bound"] == 1
    project.write("local.txt", "other")
    assert project.pytest().code == 0
    assert project.ran == ["test_local"] * 2


def test_when_a_left_out_file_appears_in_a_directory_a_test_listed_the_next_run_runs_that_test_again(project: Project) -> None:
    """When a left-out file appears in a directory a test listed, the next run runs that test again."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    project.write("things/one.txt", "1")
    lists = f"import os\n    assert {project.marker!r}\n    os.listdir('things')"
    project.write("test_a.py", project.noting("test_list", lists))
    passes(project)
    assert "1 answered earlier" in passes(project).output
    project.write("things/local.txt", "here")
    passes(project)
    assert project.ran == ["test_list"] * 2


def test_when_a_file_changes_after_a_run_starts_and_before_a_test_reads_it_the_last_line_ends_with_1_answers_not_shared_a_file_changed_during_the_run_and_the_next_run_runs_the_test_again(project: Project) -> None:
    """When a file changes after a run starts and before a test reads it, the last line ends with `1 answers not shared: a file changed during the run`, and the next run runs the test again."""
    body = "from pathlib import Path\n    data = Path('data.txt')\n    if data.read_text() == 'old\\n':\n        data.write_text('new\\n')"
    project.write("data.txt", "old\n")
    project.write("test_data.py", project.noting("test_data", body))
    first = passes(project)
    assert first.said[-1].endswith(", 1 answers not shared: a file changed during the run"), first.output
    second = passes(project)
    assert "not shared" not in second.said[-1], second.output
    assert project.ran == ["test_data", "test_data"]
