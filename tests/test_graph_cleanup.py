"""A cleanup that runs and fails here must fail the run and be reported as failed."""

import json
from textwrap import dedent

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

RECEIPT = "TestTorrent observation receipt "

# The finalizers fail only while BREAK is set, which no binding covers.
CONFTEST = """
    import os
    import pytest

    @pytest.fixture(scope="module")
    def resource():
        mark("setup")
        yield 1
        mark("teardown")
        assert not os.environ.get("BREAK"), "finalizer broke"
"""


def write(project, name, source):
    helper = (
        "\n\ndef mark(word):\n"
        f"    open({str(project.marker)!r}, 'a').write(word + '\\n')\n"
    )
    project.write(name, dedent(source).lstrip("\n") + helper)


def run(project):
    """Return the exit code, the marks, and each (case, phase, outcome) sent."""
    # The receipts are logged at DEBUG.
    code, _ = project.run("--log-cli-level=DEBUG")
    marks = project.marker.read_text().split() if project.marker.exists() else []
    receipts = [
        json.loads(line.partition(RECEIPT)[2])
        for line in project.output
        if RECEIPT in line
    ]
    sent = [
        (receipt["case"], receipt["phase"], receipt["outcome"])
        for receipt in receipts
        if receipt["phase"] != "discovery" and receipt["disposition"] == "applied"
    ]
    return code, sorted(marks), sent


def users(project):
    write(project, "conftest.py", CONFTEST)
    for name in ("a", "b"):
        write(
            project,
            f"test_{name}.py",
            f"""
            def test_{name}(resource):
                mark("{name}")
            """,
        )


def test_failing_finalizer_next_to_a_reused_body_fails_the_run(project, monkeypatch):
    users(project)
    code, marks, _ = run(project)
    assert code == 0
    assert marks == ["a", "b", "setup", "setup", "teardown", "teardown"]

    project.edit("test_b.py", 'mark("b")', 'mark("b2")')
    monkeypatch.setenv("BREAK", "1")
    code, marks, sent = run(project)

    assert (code, marks) == (1, ["b2", "setup", "teardown"])
    assert sorted(sent) == [
        ("test_b.py::test_b", "body", "pass"),
        ("test_b.py::test_b", "cleanup", "fail"),
        ("test_b.py::test_b", "setup", "pass"),
    ]


def test_finalizer_closed_by_an_unshared_test_reports_failed_cleanup(
    project, monkeypatch
):
    project.write("extra.py", "VALUE = 1\n")
    write(
        project,
        "conftest.py",
        CONFTEST.replace('scope="module"', 'scope="session"'),
    )
    write(
        project,
        "test_a.py",
        """
        def test_a(resource):
            mark("a")
        """,
    )
    # An environment-dependent import leaves this file's accepted goals unusable.
    write(
        project,
        "test_z.py",
        """
        import os

        if os.environ.get("BREAK"):
            import extra

        def test_z(resource):
            mark("z")

        def test_fails():
            assert False
        """,
    )
    code, marks, _ = run(project)
    assert (code, marks) == (1, ["a", "setup", "teardown", "z"])

    project.edit("test_a.py", 'mark("a")', 'mark("a2")')
    monkeypatch.setenv("BREAK", "1")
    code, marks, sent = run(project)

    assert (code, marks) == (1, ["a2", "setup", "teardown", "z"])
    assert ("test_a.py::test_a", "cleanup", "fail") in sent
    assert not any(case.startswith("test_z.py") for case, _, _ in sent)


def test_reused_bodies_establish_no_fixture(project, monkeypatch):
    users(project)
    assert run(project)[0] == 0

    monkeypatch.setenv("BREAK", "1")
    assert run(project) == (0, [], [])


@pytest.mark.parametrize("scope", ["function", "module"])
@pytest.mark.parametrize("xdist", [(), ("-n", "2")])
def test_a_failed_cleanup_runs_again_until_it_passes(
    project, monkeypatch, scope, xdist
):
    write(
        project, "conftest.py", CONFTEST.replace('scope="module"', f'scope="{scope}"')
    )
    write(
        project,
        "test_a.py",
        """
        def test_a(resource):
            mark("a")
        """,
    )

    def attempt():
        project.marker.unlink(missing_ok=True)
        code, _ = project.run(*xdist)
        marks = project.marker.read_text().split() if project.marker.exists() else []
        return code, sorted(marks)

    everything = ["a", "setup", "teardown"]
    monkeypatch.setenv("BREAK", "1")
    assert attempt() == (1, everything)
    assert attempt() == (1, everything)
    monkeypatch.delenv("BREAK")
    assert attempt() == (0, everything)
    assert attempt() == (0, [])
