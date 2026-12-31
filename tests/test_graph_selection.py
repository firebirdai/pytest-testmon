"""Selecting tests out of a run changes which answers it asks for, not the answers."""

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

SELECTIONS = {
    "-m": ("-m", "not slow"),
    "-k": ("-k", "not left"),
    "--deselect": ("--deselect", "test_a.py::test_left"),
}

# What changes how results are shown or when a session stops, not what a test does.
REPORTING = [
    ("-v",),
    ("-ra",),
    ("--junit-xml=report.xml",),
    ("-x",),
    ("--maxfail=5",),
    ("--tb=short",),
    ("--durations=3",),
    ("--showlocals",),
    ("--color=yes",),
    ("--disable-warnings",),
]


def suite(project, left="pass"):
    project.write(
        "pytest.ini", f"[pytest]\ntmnet_url = {project.url}\nmarkers = slow\n"
    )
    project.write(
        "test_a.py",
        f"""
        import pytest

        @pytest.mark.slow
        def test_left():
            record()
            {left}

        def test_right():
            record()
        """,
    )
    project.write(
        "test_b.py",
        """
        def test_other():
            record()
        """,
    )


def run(project, *arguments):
    return project.run("--testmon-forceselect", *arguments)


@pytest.mark.parametrize("selection", SELECTIONS.values(), ids=SELECTIONS)
def test_a_full_run_reuses_what_a_selective_run_proved(project, selection):
    suite(project)
    assert run(project, *selection) == (0, 2)

    assert run(project) == (0, 1)
    assert run(project) == (0, 0)


@pytest.mark.parametrize("selection", SELECTIONS.values(), ids=SELECTIONS)
def test_a_selective_run_reuses_what_a_full_run_proved(project, selection):
    suite(project)
    assert run(project) == (0, 3)

    assert run(project, *selection) == (0, 0)


@pytest.mark.parametrize("selection", SELECTIONS.values(), ids=SELECTIONS)
def test_a_test_that_was_selected_out_is_not_proven(project, selection):
    suite(project, left="assert False")
    assert run(project, *selection) == (0, 2)

    assert run(project) == (1, 1)


@pytest.mark.parametrize("arguments", REPORTING, ids=" ".join)
def test_reporting_options_keep_the_answers(project, arguments):
    suite(project)
    assert run(project) == (0, 3)

    assert run(project, *arguments) == (0, 0)


@pytest.mark.parametrize("selection", SELECTIONS.values(), ids=SELECTIONS)
def test_a_repeated_selective_run_runs_nothing(project, selection):
    suite(project)
    assert run(project, *selection) == (0, 2)

    assert run(project, *selection) == (0, 0)


@pytest.mark.parametrize("selection", SELECTIONS.values(), ids=SELECTIONS)
def test_a_selective_run_without_forceselect_publishes_what_it_ran(project, selection):
    suite(project, left="assert False")
    assert project.run(*selection) == (0, 2)

    assert run(project) == (1, 1)


def test_a_run_that_selects_nothing_publishes_and_still_runs_all(project):
    suite(project)
    assert project.run("--testmon-noselect") == (0, 3)

    assert run(project) == (0, 0)
    assert project.run("--testmon-noselect") == (0, 3)


def test_a_test_a_stopped_run_never_reached_is_not_proven(project):
    suite(project, left="assert False")
    assert run(project, "-x") == (1, 1)

    assert run(project) == (1, 3)
