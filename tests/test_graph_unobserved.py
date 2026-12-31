"""What was not observed is never read as consumed nothing."""

import pytest

pytest_plugins = ("pytester", "tests.graph_project", "tests.graph_server_rule")

FIXTURE = """
    import pytest

    @pytest.fixture{scope}
    def built(request):
        {body}
"""

SHAPES = {
    "conftest-fixture": ("", "return request.module.build()"),
    "installed-plugin-fixture": ("", "return request.module.build()"),
    "yield-teardown": ("", "yield True\n        assert request.module.build()"),
}


@pytest.mark.parametrize("workers", ("0", "2"))
@pytest.mark.parametrize("shape", SHAPES)
def test_what_only_setup_or_cleanup_consumed_runs_the_test_again(
    project, current_server, shape, workers
):
    scope, body = SHAPES[shape]
    fixture = FIXTURE.format(scope=scope, body=body)
    if shape == "installed-plugin-fixture":
        # Outside the checkout, as an installed plugin would be.
        outside = project.root.parent / "installed_plugin.py"
        outside.write_text(fixture.replace("\n    ", "\n").lstrip())
        project.write(
            "conftest.py",
            f"""
            import sys

            sys.path.append({str(outside.parent)!r})
            pytest_plugins = ["installed_plugin"]
            """,
        )
    else:
        project.write("conftest.py", fixture)
    project.write("helper.py", "def limit():\n    return 1\n")
    project.write(
        "test_a.py",
        """
        from helper import limit

        def build():
            return limit()

        def test_0(built):
            record()
            assert built

        def test_1(built):
            record()
            assert built
        """,
    )
    assert project.run("-n", workers) == (0, 2)
    assert project.run("-n", workers) == (0, 0)

    # Still passing: the tests run, publish again, and are then reused.
    project.edit("helper.py", "return 1", "return 2")
    assert project.run("-n", workers) == (0, 2)
    assert project.run("-n", workers) == (0, 0)

    project.edit("helper.py", "return 2", "return 0")
    assert project.run("-n", workers) == (1, 2)


def test_a_protocol_that_skips_the_phase_hooks_is_never_a_pass(project):
    project.write(
        "conftest.py",
        """
        from _pytest.runner import CallInfo

        def pytest_runtest_protocol(item):
            for when in ("setup", "call", "teardown"):
                step = item.runtest if when == "call" else (lambda: None)
                call = CallInfo.from_call(step, when)
                report = item.ihook.pytest_runtest_makereport(item=item, call=call)
                item.ihook.pytest_runtest_logreport(report=report)
            return True
        """,
    )
    project.write("helper.py", "def limit():\n    return 1\n")
    project.write(
        "test_a.py",
        """
        from helper import limit

        def test_0():
            record()
            assert limit()
        """,
    )
    # Unobserved is inconclusive: the run is not accepted, so not a pass.
    assert project.run() == (1, 1)

    project.edit("helper.py", "return 1", "return 0")

    assert project.run() == (1, 1)
