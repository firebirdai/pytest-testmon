"""Tests of plugin, each named by a sentence of the model or the README. Bodies are not written."""

import importlib
import re

import pytest

pytest_plugins = ["pytester"]


# README
def test_it_has_one_option_testtorrent_and_every_option_it_accepts_does_something_b28(pytester: pytest.Pytester) -> None:
    """It has one option, `--testtorrent`, and every option it accepts does something; B28."""
    help = pytester.runpytest_subprocess("--help").stdout.str()
    assert set(re.findall(r"--\w*testtorrent[\w-]*", help)) == {"--testtorrent"}


# README
def test_with_testtorrent_one_invocation_runs_and_without_it_pytest_is_left_alone(pytester: pytest.Pytester) -> None:
    """With `--testtorrent` one invocation runs, and without it pytest is left alone."""
    pytester.makepyfile("def test_a():\n    assert True\n")
    alone = pytester.runpytest_subprocess()
    alone.assert_outcomes(passed=1)
    assert "facts held" not in alone.stdout.str()
    shared = pytester.runpytest_subprocess("--testtorrent")
    assert shared.stdout.str().count("root: ") == 1


# README; B30
def test_without_a_key_the_run_stops_and_says_which_variable_is_unset_b30(pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a key the run stops and says which variable is unset; B30."""
    monkeypatch.setenv("TESTTORRENT_URL", "http://server")
    monkeypatch.delenv("TESTTORRENT_API_KEY", raising=False)
    result = pytester.runpytest_subprocess("--testtorrent")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stdout.fnmatch_lines(["testtorrent: TESTTORRENT_API_KEY is unset"])


# §5 two rules; B24
def test_a_found_question_is_never_reported_as_passed_and_an_asked_one_never_as_found_b24(pytester: pytest.Pytester) -> None:
    """A found question is never reported as passed, and an asked one never as found; B24."""
    pytester.makepyfile("def test_a():\n    assert True\n")
    first = pytester.runpytest_subprocess("--testtorrent")
    assert "0 found, " in first.stdout.str()
    second = pytester.runpytest_subprocess("--testtorrent")
    assert ", 0 asked" in second.stdout.str()
    assert "passed" not in second.stdout.str()


# §5 two rules; B1
def test_a_found_test_produces_no_pytest_test_report_b1(pytester: pytest.Pytester) -> None:
    """A found test produces no pytest test report; B1."""
    pytester.makepyfile("def test_a():\n    assert True\n")
    pytester.runpytest_subprocess("--testtorrent")
    pytester.runpytest_subprocess("--testtorrent", "--junitxml=report.xml")
    assert "<testcase" not in (pytester.path / "report.xml").read_text()


# §5 two rules; B24
def test_a_test_that_ran_reports_its_own_outcome_even_if_a_peer_s_answer_landed_first_b24(pytester: pytest.Pytester) -> None:
    """A test that ran reports its own outcome, even if a peer's answer landed first; B24."""
    pytester.makepyfile("def test_a():\n    assert 1 == 2\n")
    result = pytester.runpytest_subprocess("--testtorrent")
    assert result.ret == pytest.ExitCode.TESTS_FAILED
    result.stdout.fnmatch_lines(["*FAILED *::test_a (call)*"])


# §2 discovery
def test_which_files_are_test_files_is_decided_by_pytest_s_own_configuration(pytester: pytest.Pytester, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Which files are test files is decided by pytest's own configuration."""
    ran = tmp_path_factory.mktemp("ran")
    body = "import pathlib\ndef test_a():\n    pathlib.Path({!r}).touch()\n"
    pytester.makeini("[pytest]\npython_files = check_*.py\n")
    pytester.makepyfile(check_one=body.format(str(ran / "check")))
    pytester.makepyfile(test_two=body.format(str(ran / "test")))
    pytester.runpytest_subprocess("--testtorrent")
    assert [path.name for path in ran.iterdir()] == ["check"]


# §2 answering
def test_set_up_call_and_tear_down_go_through_pytest_s_own_protocols(pytester: pytest.Pytester, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Set-up, call and tear-down go through pytest's own protocols."""
    ran = tmp_path_factory.mktemp("ran")
    pytester.makepyfile(
        "import pathlib\nimport pytest\n"
        f"RAN = pathlib.Path({str(ran)!r})\n"
        "@pytest.fixture\ndef made():\n"
        "    (RAN / 'setup').touch()\n    yield\n    (RAN / 'teardown').touch()\n"
        "def test_a(made):\n    (RAN / 'call').touch()\n"
    )
    pytester.runpytest_subprocess("--testtorrent")
    assert sorted(path.name for path in ran.iterdir()) == ["call", "setup", "teardown"]


# DECISIONS; RULES 11
def test_python_is_the_thin_pytest_entry_point_and_loop_only_the_root_walk_and_the_trace_reading() -> None:
    """Python is the thin pytest entry point and loop; only the root walk and the trace reading are Zig."""
    native = importlib.import_module("testtorrent._native")
    assert not str(native.__file__).endswith(".py")
    assert callable(native.Project) and callable(native.consumed)


# README
def test_the_one_command_is_pytest_testtorrent(pytester: pytest.Pytester) -> None:
    """The one command is `pytest --testtorrent`."""
    pytester.makepyfile("def test_a():\n    assert True\n")
    result = pytester.runpytest_subprocess("--testtorrent")
    assert result.ret == pytest.ExitCode.OK
    result.stdout.fnmatch_lines(["root: *", "questions: *", "* found, * asked (*)"])


# §6; B27
def test_with_another_runner_asked_for_the_run_stops_and_says_to_drop_it_b27(pytester: pytest.Pytester) -> None:
    """With another runner asked for, the run stops and says to drop it; B27."""
    pytester.makeconftest(
        "def pytest_addoption(parser):\n"
        "    parser.addoption('--numprocesses', type=int)\n"
    )
    result = pytester.runpytest_subprocess("--testtorrent", "--numprocesses=4")
    assert result.ret == pytest.ExitCode.USAGE_ERROR
    result.stdout.fnmatch_lines(["testtorrent: *drop -n"])
