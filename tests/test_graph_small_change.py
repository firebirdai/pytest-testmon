"""A run that changed little reads little: files with nothing to run stay unread."""

import ast
import pytest

pytest_plugins = ("pytester", "tests.graph_project")

WORKERS = (("-n", "0"), ("-n", "4"))


def files(project, count=3):
    project.write("helper.py", "def limit():\n    return 1\n")
    for name in range(count):
        project.write(
            f"test_{name}.py",
            f"FILE = {name}\ndef test_a():\n    record()\n\ndef test_b():\n    record()\n",
        )
    project.write(
        "test_h.py",
        "from helper import limit\ndef test_h():\n    record()\n    assert limit()\n",
    )


@pytest.mark.parametrize("workers", WORKERS)
def test_a_new_file_reads_no_manifest_and_counts_the_reused(project, workers):
    files(project)
    assert project.run(*workers) == (0, 7)
    project.write("test_new.py", "def test_n():\n    record()\n")
    assert project.run(*workers) == (0, 1)
    assert "TestTorrent: 8 tests, 1 selected to run, 7 reused" in "\n".join(
        project.output
    )


def test_an_edited_body_runs_its_file_alone(project):
    files(project)
    project.run()
    project.write("test_1.py", "def test_a():\n    record()\n    assert 0\n")
    assert project.run() == (1, 1)


@pytest.mark.parametrize("change", ["helper", "deleted", "new-file"])
def test_unfinished_work_runs_what_plain_pytest_fails_on(project, change):
    files(project)
    project.run()
    if change == "helper":
        project.write("helper.py", "def limit():\n    return 0\n")
        assert project.run() == (1, 1)
    elif change == "deleted":
        (project.root / "helper.py").unlink()
        assert project.run()[0] == 2
    else:
        project.write("test_new.py", "def test_n():\n    assert 0\n")
        assert project.run()[0] == 1


def test_listing_the_reused_still_names_each(project):
    files(project)
    flags = ("--testmon-list-reused", "-v")
    project.run(*flags)
    project.write("test_new.py", "def test_n():\n    record()\n")
    assert project.run(*flags) == (0, 1)
    assert "test_0.py::test_b SKIPPED" in "\n".join(project.output)


@pytest.mark.parametrize("workers", WORKERS)
def test_a_refused_completion_fails_and_names_what_is_unresolved(project, workers):
    files(project)
    project.run(*workers)
    project.write("test_new.py", "def test_n():\n    record()\n")
    project.service.withdraws = True
    code, ran = project.run(*workers)
    output = "\n".join(project.output)
    if workers == ("-n", "0"):
        # One process can still run what the service reopened, files unread and all.
        assert (int(code), ran) == (1, 8)
        assert "did not accept this run as complete" in output
    else:
        assert (int(code), ran) == (1, 1)
        assert "no longer shows them as passed" in output
        assert "test_0.py::test_a" in output and "test_2.py::test_b" in output


def exchanged(project):
    """Exchanges, and what they read: a manifest read would grow both."""
    marker = "HTTP totals before completion: "
    line = next(line for line in project.output if marker in line)
    totals = ast.literal_eval(line.partition(marker)[2])
    return totals["counts"]["exchange"], totals["received_bytes"]["exchange"]


def test_what_a_small_change_exchanges_does_not_grow_with_the_suite(project):
    files(project, 3)
    project.run()
    project.write(
        "test_0.py", "def test_a():\n    record()\n\ndef test_c():\n    record()\n"
    )
    project.run()
    small = exchanged(project)
    for name in range(3, 30):
        project.write(f"test_{name}.py", "def test_a():\n    record()\n")
    project.run()
    project.write(
        "test_1.py", "def test_a():\n    record()\n\ndef test_c():\n    record()\n"
    )
    project.run()
    assert exchanged(project) == small
