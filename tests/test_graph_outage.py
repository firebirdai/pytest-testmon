"""A service that fails never changes what pytest runs or reports."""

from collections import Counter
from xml.etree import ElementTree

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

# The request at which the service dies, by the phase of the run it belongs to.
PHASES = {
    "version": ("version", 1),
    "open": ("open", 1),
    "first plan": ("plan", 1),
    "discovery": ("observations", 1),
    "mid-run lease": ("attempts", 2),
    "mid-run results": ("observations", 2),
    "completion": ("completion", 1),
}
UNAVAILABLE = "TestTorrent: the service is unavailable"
JUNIT = "--junitxml=../junit.xml"


def three_files(project, *, failing=False):
    for name in "abc":
        project.write(
            f"test_{name}.py",
            "".join(f"def test_{i}():\n    record()\n" for i in range(150)),
        )
    if failing:
        project.write("test_z.py", "def test_broken():\n    record()\n    assert 0\n")


def reported(project):
    """How often the JUnit file of the last run names each test."""
    cases = ElementTree.parse(project.root.parent / "junit.xml").iter("testcase")
    return Counter((case.get("classname"), case.get("name")) for case in cases)


def assert_each_test_once(project, count):
    found = reported(project)
    assert len(found) == count and set(found.values()) == {1}, found.most_common(3)


def die_at(project, phase, failure):
    if not project.service:
        pytest.skip("needs a service that can be stopped")
    project.service.down = None
    project.service.seen.clear()
    project.service.outage = (*PHASES[phase], failure)


def assert_plain(project, code, ran, expected_code, expected_ran):
    assert (code, ran) == (expected_code, expected_ran), "\n".join(project.output)
    assert sum(UNAVAILABLE in line for line in project.output) == 1
    assert not any("INTERNALERROR" in line for line in project.output)


@pytest.mark.parametrize("arguments", [(), ("-n", "4")], ids=["serial", "xdist"])
@pytest.mark.parametrize("failure", ["503", "gone"])
@pytest.mark.parametrize("phase", PHASES)
def test_an_outage_leaves_a_plain_pytest_run(project, phase, failure, arguments):
    three_files(project, failing=True)
    die_at(project, phase, failure)

    code, ran = project.run(*arguments, "--junitxml=../junit.xml")

    assert project.service.down == failure, "the run never reached that phase"
    assert_plain(project, code, ran, pytest.ExitCode.TESTS_FAILED, 451)
    assert any("1 failed, 450 passed" in line for line in project.output)
    assert_each_test_once(project, 451)


@pytest.mark.parametrize("arguments", [(), ("-n", "4")], ids=["serial", "xdist"])
@pytest.mark.parametrize(
    "phase", ["first plan", "discovery", "mid-run lease", "completion"]
)
def test_an_outage_reuses_nothing(project, phase, arguments):
    """Tests already answered when the service died run after all."""
    three_files(project)
    arguments = (*arguments, "--junitxml=../junit.xml", "--testmon-list-reused")
    assert project.run(*arguments) == (0, 450)
    project.edit("test_b.py", "def test_7()", "def test_seven()")
    if phase == "completion":
        die_at(project, phase, "503")
    else:
        die_at(project, phase, "gone")

    code, ran = project.run(*arguments)

    assert project.service.down, "the run never reached that phase"
    # Under xdist the workers are gone by the time completion fails, so the two
    # unchanged files keep the answers the healthy service gave.
    kept = 300 if phase == "completion" and "-n" in arguments else 0
    assert_plain(project, code, ran, 0, 450 - kept)
    assert_each_test_once(project, 450)
    said = [line for line in project.output if "300 tests stay reused" in line]
    assert len(said) == (1 if kept else 0)


def test_a_service_that_stops_answering_is_given_up_on(project):
    three_files(project)
    project.write(
        "conftest.py",
        """
        import testmon.http.session

        testmon.http.session.READ_TIMEOUT = 0.5
        """,
    )
    die_at(project, "mid-run lease", "hang")

    code, ran = project.run("-n", "4")

    assert_plain(project, code, ran, 0, 450)


@pytest.mark.parametrize("failing", [False, True])
def test_a_run_the_service_will_not_complete_keeps_pytests_result(project, failing):
    """A peer can change the plan between the last read and completion."""
    if not project.service:
        pytest.skip("needs a service that can be told to refuse completion")
    three_files(project, failing=failing)
    project.service.refuses_completion = True

    code, ran = project.run("-n", "4")

    assert (code, ran) == (1, 450 + failing), "\n".join(project.output)
    said = [line for line in project.output if "did not accept this run" in line]
    assert len(said) == (0 if failing else 1)
    assert not any("INTERNALERROR" in line for line in project.output)


def withdraw_at_completion(project):
    """Two files reused, one slow enough to still be running at the last lease."""
    if not project.service:
        pytest.skip("needs a service that can be told to withdraw answers")
    three_files(project)
    # The reporting options are part of what is answered, so warm up with them.
    assert project.run("-n", "2", JUNIT) == (0, 450)
    project.edit(
        "test_b.py",
        "def test_7():\n",
        "def test_7():\n    __import__('time').sleep(2)\n",
    )
    project.service.withdraws = True


def test_a_reused_test_that_can_no_longer_run_fails_the_run(project):
    # The workers are gone by the time the service says these are unproven.
    withdraw_at_completion(project)

    code, ran = project.run("-n", "2", JUNIT)

    assert (code, ran) == (pytest.ExitCode.TESTS_FAILED, 150), project.output
    said = "\n".join(project.output)
    assert "no longer shows them as passed" in said
    assert "test_a.py::test_0" in said and "test_c.py::test_149" in said


def test_a_withdrawn_answer_is_run_in_the_same_session(project):
    withdraw_at_completion(project)

    code, ran = project.run(JUNIT)

    # They ran and passed, but the service still will not complete the run.
    assert (code, ran) == (1, 450), "\n".join(project.output)
    said = "\n".join(project.output)
    assert "450 tests, 150 selected to run" in said
    assert "did not accept this run" in said
    assert_each_test_once(project, 450)
