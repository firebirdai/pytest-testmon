"""Every user of a wider-scoped fixture depends on what setting it up consumed."""

import pytest

pytest_plugins = ("pytester", "tests.graph_project", "tests.graph_server_rule")

# The fixtures reach helper.limit through the test module, which alone imports it.
FIXTURES = {
    "session": """
        import pytest

        @pytest.fixture(scope="session")
        def shared(request):
            assert request.session.items[0].module.opened()
            yield True
    """,
    "session-autouse": """
        import pytest

        @pytest.fixture(scope="session", autouse=True)
        def shared(request):
            assert request.session.items[0].module.opened()
    """,
    "module": """
        import pytest

        @pytest.fixture(scope="module")
        def shared(request):
            assert request.module.opened()
            yield True
    """,
    "package": """
        import pytest

        @pytest.fixture(scope="package")
        def shared(request):
            assert request.session.items[0].module.opened()
            yield True
    """,
    "transitive": """
        import pytest

        @pytest.fixture(scope="session")
        def inner(request):
            assert request.session.items[0].module.opened()
            return True

        @pytest.fixture(scope="session")
        def shared(inner):
            return inner
    """,
}

TEST = """
    from helper import limit

    def opened():
        return limit()

    def test_0({argument}):
        record()

    def test_1({argument}):
        record()
"""


def write(project, shape, workers):
    project.write("helper.py", "def limit():\n    return 1\n")
    project.write("conftest.py", FIXTURES[shape])
    project.write("__init__.py", "")
    argument = "" if shape == "session-autouse" else "shared"
    for name in ("test_a.py", "test_b.py"):
        project.write(name, TEST.format(argument=argument))
    assert project.run("-n", workers)[0] == 0
    assert project.run("-n", workers) == (0, 0)


def errors(project):
    return project.output[-1].split("errors")[0].split()[-1]


@pytest.mark.parametrize("workers", ("0", "2"))
@pytest.mark.parametrize("shape", FIXTURES)
def test_changed_setup_code_reruns_every_user(project, current_server, shape, workers):
    write(project, shape, workers)

    project.edit("helper.py", "return 1", "return 0")

    assert project.run("-n", workers)[0] == 1
    assert errors(project) == "4"


@pytest.mark.parametrize("workers", ("0", "2"))
@pytest.mark.parametrize("gone", ("deleted", "not-collected"))
def test_setup_code_is_checked_without_the_test_that_ran_it(
    project, current_server, gone, workers
):
    write(project, "session", workers)
    arguments = ["-n", workers]
    if gone == "deleted":
        (project.root / "test_a.py").unlink()
    else:
        arguments += ["test_b.py"]

    project.edit("helper.py", "return 1", "return 0")

    assert project.run(*arguments)[0] == 1
    assert errors(project) == "2"
