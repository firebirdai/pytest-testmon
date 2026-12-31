"""What pytest does not fail a session for is a recorded answer, and completes."""

import pytest
from xml.etree import ElementTree

pytest_plugins = ("pytester", "tests.graph_project")

WORKERS = (("-n", "0"), ("-n", "4"))
SUITE = """
    import os
    import pytest

    def test_passes():
        record()

    @pytest.mark.skip(reason="marked")
    def test_marked():
        record()

    @pytest.mark.skipif("os.environ.get('PROBE_VALUE') != 'on'", reason="off")
    def test_conditional():
        record()

    def test_skips_itself():
        record()
        pytest.skip("runtime")

    @pytest.mark.xfail
    def test_expected():
        record()
        assert 0

    @pytest.mark.xfail(run=False)
    def test_never_run():
        record()
"""


def said(project):
    return "\n".join(project.output)


def completed(project):
    return "did not accept" not in said(project) and "unconfirmed" not in said(project)


@pytest.mark.parametrize("workers", WORKERS)
def test_skips_and_xfails_complete_and_are_reused(project, workers):
    project.write("test_a.py", SUITE)
    assert project.run(*workers) == (0, 3)
    assert completed(project)
    assert "1 passed, 3 skipped, 2 xfailed" in said(project)
    # The runtime skip and the conditional one run again; only one reaches a body.
    assert project.run(*workers) == (0, 1)
    assert "6 tests, 2 selected to run, 4 reused" in said(project)
    assert completed(project)


def test_reused_verdicts_are_counted(project):
    project.write("test_a.py", SUITE)
    project.write("test_b.py", "def test_b():\n    record()\n")
    project.run()
    project.write(
        "test_b.py", "def test_b():\n    record()\n\ndef test_c():\n    record()\n"
    )
    assert project.run() == (0, 3)
    assert "4 reused (1 skipped, 2 xfailed when recorded)" in said(project)


def test_listing_reports_a_reused_xfail_as_one(project):
    project.write("test_a.py", SUITE)
    flags = ("--testmon-list-reused",)
    project.run(*flags)
    assert project.run(*flags) == (0, 1)
    # Every reused test is a skip in pytest's count; an expected failure is not.
    assert "4 skipped, 2 xfailed" in said(project)


@pytest.mark.parametrize(
    "condition",
    [
        "\"open('flag').read().strip() == 'off'\"",
        "open('flag').read().strip() == 'off', reason='off'",
    ],
)
def test_a_changed_skip_condition_runs_the_test(project, condition):
    project.write("flag", "off")
    project.write(
        "test_a.py",
        f"""
        import pytest

        @pytest.mark.skipif({condition})
        def test_x():
            record()
            assert 0
        """,
    )
    assert project.run() == (0, 0)
    assert project.run() == (0, 0)
    project.write("flag", "on")
    code, ran = project.run()
    assert (int(code), ran) == (1, 1)


def test_a_strict_unexpected_pass_fails_every_run(project):
    project.write(
        "test_a.py",
        "import pytest\n\n@pytest.mark.xfail(strict=True)\ndef test_x():\n    record()\n",
    )
    for _ in range(2):
        code, ran = project.run()
        assert (int(code), ran) == (1, 1)


def test_a_failed_setup_fails_and_completes(project):
    project.write(
        "test_a.py",
        "import pytest\n\n@pytest.fixture\ndef broken():\n    raise RuntimeError\n\n"
        "def test_x(broken):\n    record()\n",
    )
    assert int(project.run()[0]) == 1
    assert completed(project)


@pytest.mark.parametrize(
    "arguments", [("-k", "test_passes"), ("--deselect", "test_a.py::test_marked")]
)
def test_a_selection_of_the_tests_completes(project, arguments):
    project.write("test_a.py", SUITE)
    assert int(project.run(*arguments)[0]) == 0
    assert completed(project)


@pytest.mark.parametrize("workers", WORKERS)
def test_a_run_the_service_never_accepts_fails(project, workers):
    project.write("test_a.py", "def test_a():\n    record()\n")
    project.run(*workers)
    project.write("test_b.py", "def test_b():\n    record()\n")
    project.service.refuses_completion = True
    code, _ran = project.run(*workers)
    assert int(code) == 1
    assert "did not accept this run" in said(project)


@pytest.mark.parametrize("workers", WORKERS)
def test_the_refusal_names_what_is_unfinished(project, workers):
    for name in "ab":
        project.write(f"test_{name}.py", f"def test_{name}():\n    record()\n")
    project.run(*workers)
    project.write("test_c.py", "def test_c():\n    record()\n")
    project.service.withdraws = True
    code, _ran = project.run(*workers)
    assert int(code) == 1
    assert "test_a.py::test_a" in said(project)


def test_a_reopened_run_that_is_then_accepted_passes(project):
    project.write("test_a.py", "def test_a():\n    record()\n")
    project.run()
    project.write("test_b.py", "def test_b():\n    record()\n")
    project.service.refusals = 4
    assert project.run() == (0, 2)
    assert int(project.run()[0]) == 0


@pytest.mark.parametrize(
    "skipping",
    [
        "@pytest.mark.skipif(os.environ.get('PROBE_VALUE') is None, reason='env')\n"
        "def test_x():\n    record()\n",
        "def test_x():\n    if not os.environ.get('PROBE_VALUE'):\n"
        "        pytest.skip('env')\n    record()\n",
        "@pytest.fixture\ndef service():\n    if not os.environ.get('PROBE_VALUE'):\n"
        "        pytest.skip('env')\n\ndef test_x(service):\n    record()\n",
        "@pytest.mark.xfail(os.environ.get('PROBE_VALUE') is None, reason='env')\n"
        "def test_x():\n    record()\n    assert os.environ.get('PROBE_VALUE')\n",
    ],
    ids=["skipif", "in-body", "in-setup", "conditional-xfail"],
)
def test_a_conditional_skip_is_not_reused(project, monkeypatch, skipping):
    project.write("test_a.py", "import os\nimport pytest\n\n" + skipping)
    for _ in range(2):
        assert int(project.run()[0]) == 0
        assert completed(project)
    monkeypatch.setenv("PROBE_VALUE", "set")
    code, ran = project.run()
    assert (int(code), ran) == (0, 1)


def test_a_skip_a_hook_added_is_not_reused(project, monkeypatch):
    project.write(
        "conftest.py",
        """
        import os
        import pytest

        def pytest_collection_modifyitems(items):
            if not os.environ.get("PROBE_VALUE"):
                for item in items:
                    item.add_marker(pytest.mark.skip(reason="env"))
        """,
    )
    project.write("test_a.py", "def test_x():\n    record()\n")
    for _ in range(2):
        assert project.run() == (0, 0)
        assert completed(project)
    monkeypatch.setenv("PROBE_VALUE", "set")
    assert project.run() == (0, 1)


def test_a_module_that_skips_itself_is_not_reused(project, monkeypatch):
    project.write(
        "test_a.py",
        "import os\nimport pytest\n\nif not os.environ.get('PROBE_VALUE'):\n"
        "    pytest.skip('env', allow_module_level=True)\n\n"
        "def test_x():\n    record()\n",
    )
    project.write("test_b.py", "def test_b():\n    record()\n")
    project.run()
    project.run()
    monkeypatch.setenv("PROBE_VALUE", "set")
    assert project.run() == (0, 1)


def test_recovery_reports_every_test_of_an_unread_file(project):
    project.write(
        "test_a.py", "def test_one():\n    record()\n\ndef test_two():\n    record()\n"
    )
    project.run()
    project.write("test_b.py", "def test_b():\n    record()\n")
    project.service.withdraws = True
    junit = project.root.parent / "junit.xml"
    code, ran = project.run("-rA", "--junitxml=../junit.xml")
    assert (int(code), ran) == (1, 3)
    cases = ElementTree.parse(junit).iter("testcase")
    assert sorted(case.get("name") for case in cases) == [
        "test_b",
        "test_one",
        "test_two",
    ]
    assert "PASSED test_a.py::test_two" in said(project)


def test_a_rejected_observation_names_what_it_was_about(project):
    project.write("test_a.py", "def test_named():\n    record()\n")
    project.service.rejects_observations = True
    code, ran = project.run()
    assert int(code) != 0 and ran == 1
    output = said(project)
    assert "rejected the results of" in output
    assert "test_a.py::test_named" in output
