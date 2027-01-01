"""A warm collaborative run must rerun a test whenever its import-time inputs change."""

import importlib
import os
import textwrap
import pytest

pytest_plugins = ("pytester", "tests.graph_project")

ENVIRONMENT_TEST = """
    import os

    def test_a():
        record()
        assert os.environ.get("PROBE_VALUE") == "good"
"""
CALC = """
    LIMIT = 1

    def limit():
        return LIMIT

    def unused():
        return 22
"""


def conftest_statement(project):
    project.write("conftest.py", "import os\nos.environ['PROBE_VALUE'] = 'good'\n")
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "conftest.py", "'good'", "'bad'"


def conftest_hook(project):
    project.write(
        "conftest.py",
        """
        import os

        def pytest_runtest_setup(item):
            os.environ["PROBE_VALUE"] = "good"
        """,
    )
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "conftest.py", '"good"', '"bad"'


def conftest_autouse_fixture(project):
    project.write(
        "conftest.py",
        """
        import os
        import pytest

        @pytest.fixture(autouse=True)
        def value():
            os.environ["PROBE_VALUE"] = "good"
        """,
    )
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "conftest.py", '"good"', '"bad"'


def conftest_patches_constant(project):
    project.write("calc.py", CALC)
    project.write("conftest.py", "import calc\ncalc.LIMIT = 1\n")
    project.write(
        "test_a.py",
        """
        from calc import limit

        def test_a():
            record()
            assert limit() == 1
        """,
    )
    return "conftest.py", "calc.LIMIT = 1", "calc.LIMIT = 2"


def helper_imported_by_conftest(project):
    project.write("settings.py", "import os\nos.environ['PROBE_VALUE'] = 'good'\n")
    project.write("conftest.py", "import settings\n")
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "settings.py", "'good'", "'bad'"


def package_init_statement(project):
    project.write("pkg/__init__.py", "import os\nos.environ['PROBE_VALUE'] = 'good'\n")
    project.write("pkg/test_a.py", ENVIRONMENT_TEST)
    return "pkg/__init__.py", "'good'", "'bad'"


def imported_constant(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        from calc import LIMIT

        def test_a():
            record()
            assert LIMIT == 1
        """,
    )
    return "calc.py", "LIMIT = 1", "LIMIT = 2"


def attribute_constant(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        import calc

        def test_a():
            record()
            assert calc.LIMIT == 1
        """,
    )
    return "calc.py", "LIMIT = 1", "LIMIT = 2"


def transitive_constant(project):
    project.write("base.py", "LIMIT = 1\n")
    project.write("calc.py", "from base import LIMIT\n\ndef limit():\n    return 1\n")
    project.write(
        "test_a.py",
        """
        import calc

        def test_a():
            record()
            assert calc.LIMIT == 1
        """,
    )
    return "base.py", "LIMIT = 1", "LIMIT = 2"


def function_called_at_import_through_a_plain_module(project):
    project.write("calc.py", CALC)
    project.write(
        "middle.py", "from calc import limit\n\ndef middle():\n    return limit()\n"
    )
    project.write("eager.py", "from middle import middle\n\nVALUE = middle()\n")
    project.write(
        "test_a.py",
        """
        from eager import VALUE

        def test_a():
            record()
            assert VALUE == 1
        """,
    )
    return "calc.py", "return LIMIT", "return 2"


def function_called_by_a_conftest_fixture(project):
    project.write("calc.py", CALC)
    project.write(
        "conftest.py",
        """
        import pytest
        from calc import limit

        @pytest.fixture
        def value():
            return limit()
        """,
    )
    project.write(
        "test_a.py",
        """
        def test_a(value):
            record()
            assert value == 1
        """,
    )
    return "calc.py", "return LIMIT", "return 2"


def function_called_by_module_setup(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        from calc import limit

        state = None

        def setup_module(module):
            module.state = limit()

        def test_a():
            record()
            assert state == 1
        """,
    )
    return "calc.py", "return LIMIT", "return 2"


def constant_imported_inside_the_test(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        def test_a():
            record()
            from calc import LIMIT
            assert LIMIT == 1
        """,
    )
    return "calc.py", "LIMIT = 1", "LIMIT = 2"


def dynamically_imported_constant(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        import importlib

        calc = importlib.import_module("calc")

        def test_a():
            record()
            assert calc.LIMIT == 1
        """,
    )
    return "calc.py", "LIMIT = 1", "LIMIT = 2"


def local_plugin_statement(project):
    project.write("plugin.py", "import os\nos.environ['PROBE_VALUE'] = 'good'\n")
    project.write("conftest.py", "pytest_plugins = ['plugin']\n")
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "plugin.py", "'good'", "'bad'"


def file_read_while_importing(project):
    project.write("value.txt", "good\n")
    project.write(
        "conftest.py",
        """
        import os
        from pathlib import Path

        os.environ["PROBE_VALUE"] = Path("value.txt").read_text().strip()
        """,
    )
    project.write("test_a.py", ENVIRONMENT_TEST)
    return "value.txt", "good", "bad"


CHANGES = (
    conftest_statement,
    conftest_hook,
    conftest_autouse_fixture,
    conftest_patches_constant,
    helper_imported_by_conftest,
    package_init_statement,
    imported_constant,
    attribute_constant,
    transitive_constant,
    function_called_at_import_through_a_plain_module,
    function_called_by_a_conftest_fixture,
    function_called_by_module_setup,
    constant_imported_inside_the_test,
    dynamically_imported_constant,
    local_plugin_statement,
    file_read_while_importing,
)


@pytest.mark.parametrize("scenario", CHANGES, ids=lambda scenario: scenario.__name__)
def test_change_reruns_the_affected_test(project, scenario):
    name, old, new = scenario(project)
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)
    project.edit(name, old, new)
    assert project.run() == (1, 1)


@pytest.mark.parametrize("arguments", [("-n", "2"), ("-n", "2", "--dist=loadfile")])
def test_change_reruns_the_affected_test_under_xdist(project, arguments):
    name, old, new = imported_constant(project)
    assert project.run(*arguments) == (0, 1)
    assert project.run(*arguments) == (0, 0)
    project.edit(name, old, new)
    assert project.run(*arguments) == (1, 1)


def uncalled_product_function(project):
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        """
        from calc import limit

        def test_a():
            record()
            assert limit() == 1
        """,
    )
    return "calc.py"


def uncalled_product_function_under_empty_conftest(project):
    project.write("conftest.py", "")
    return uncalled_product_function(project)


def module_outside_the_closure(project):
    project.write("other.py", "def unused():\n    return 22\n")
    project.write(
        "test_other.py",
        """
        import other

        def test_other():
            assert other
        """,
    )
    project.write("conftest.py", "import os\n")
    project.write(
        "test_a.py",
        """
        def test_a():
            record()
        """,
    )
    return "other.py"


@pytest.mark.parametrize(
    "scenario",
    (
        uncalled_product_function,
        uncalled_product_function_under_empty_conftest,
        module_outside_the_closure,
    ),
    ids=lambda scenario: scenario.__name__,
)
def test_unrelated_change_keeps_the_answer(project, scenario):
    name = scenario(project)
    assert project.run() == (0, 1)
    project.edit(name, "return 22", "return 23")
    assert project.run() == (0, 0)


def test_an_import_that_depends_on_the_environment_reruns_without_aborting(
    project, monkeypatch
):
    project.write("extra.py", "VALUE = 1\n")
    project.write(
        "conftest.py",
        "import os\nif os.environ.get('PROBE_VALUE'):\n    import extra\n",
    )
    project.write(
        "test_a.py",
        """
        def test_a():
            record()

        def test_b():
            assert False
        """,
    )
    assert project.run() == (1, 1)
    monkeypatch.setenv("PROBE_VALUE", "set")
    assert project.run() == (1, 1)
    project.edit("extra.py", "VALUE = 1", "VALUE = 2")
    assert project.run() == (1, 1)


def test_one_closure_node_is_shared_by_every_test_under_a_conftest(project):
    project.write("helper.py", "VALUE = 1\n")
    project.write("conftest.py", "import helper\n")
    project.write("other.py", "def unused():\n    return 22\n")
    project.write(
        "test_many.py",
        "".join(f"def test_{index}():\n    record()\n\n\n" for index in range(50)),
    )
    service = project.service
    if service is None:
        pytest.skip("graph counts are read from the loopback service")

    def graph():
        return len(service.nodes), sum(len(n.edges) for n in service.nodes.values())

    assert project.run() == (0, 50)
    cold = graph()
    closures = [
        target
        for _, question in service.reservations
        if question.object["value"]["phase"] == "body"
        for role, shared in question.edges
        if role == "inputs"
        for role, target in service.nodes[shared].edges
        if role == "import-closure:conftest.py"
    ]
    assert len(closures) == 50 and len(set(closures)) == 1
    project.edit("other.py", "return 22", "return 23")
    assert project.run() == (0, 0)
    warm = graph()
    print(f"cold nodes={cold[0]} edges={cold[1]}")
    print(f"after unrelated edit nodes=+{warm[0] - cold[0]} edges=+{warm[1] - cold[1]}")


@pytest.mark.parametrize("arguments", [(), ("-n", "2")])
def test_an_unchanged_file_is_not_imported_again(project, arguments):
    imports = project.marker.with_suffix(".imports")
    project.write("calc.py", CALC)
    project.write(
        "test_a.py",
        f"""
        from calc import limit

        with open({str(imports)!r}, "a") as output:
            output.write("imported\\n")

        def test_a():
            record()
            assert limit() == 1
        """,
    )
    assert project.run(*arguments) == (0, 1)
    first = imports.read_text()
    assert project.run(*arguments) == (0, 0)
    assert imports.read_text() == first


@pytest.mark.parametrize("files", [1, 2])
def test_files_without_tests_still_collect_no_tests_when_unchanged(project, files):
    for index in range(files):
        project.write(f"test_empty_{index}.py", "VALUE = 1\n")
    assert project.run() == (5, 0)
    assert project.run() == (5, 0)


def test_the_import_system_listing_a_directory_is_not_an_input(project):
    project.write("helper.py", "VALUE = 1\n")
    project.write(
        "test_a.py",
        """
        import importlib

        importlib.invalidate_caches()

        from helper import VALUE

        def test_value():
            record()
            assert VALUE == 1
        """,
    )

    assert project.run() == (0, 1)
    assert project.run() == (0, 0)


@pytest.mark.parametrize("importer", ["test_a.py", "helper.py"])
def test_an_optional_import_that_appears_later_reruns_the_test(project, importer):
    optional = "try:\n    import optional\nexcept ImportError:\n    optional = None\n"
    reader = "test_a.py" if importer == "test_a.py" else "helper.py"
    project.write("helper.py", optional if reader == "helper.py" else "VALUE = 1\n")
    project.write(
        "test_a.py",
        (optional if reader == "test_a.py" else "from helper import optional\n")
        + "\n\ndef test_absent():\n    record()\n    assert optional is None\n",
    )
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)

    (project.root / "optional.py").write_text("VALUE = 1\n")

    assert project.run() == (1, 1)


def test_inputs_that_tests_share_are_one_node_and_reach_every_consumer(project):
    project.write("data.txt", "good")
    project.write("other.txt", "good")
    project.write(
        "test_a.py",
        """
        from pathlib import Path

        def read():
            record()
            assert Path("data.txt").read_text().startswith("good")
            assert Path("other.txt").read_text().startswith("good")

        def test_one():
            read()

        def test_two():
            read()
        """,
    )

    assert project.run("-n", "2") == (0, 2)

    if project.service:
        questions = [
            node
            for node in project.service.nodes.values()
            if node.object["kind"] == "question"
        ]
        flat = {
            role
            for node in questions
            for role, _ in node.edges
            if role.startswith(("read:", "import:", "code:"))
        }
        bodies = {
            dict(node.edges)["reads"]
            for node in questions
            if node.object["value"]["phase"] == "body" and "reads" in dict(node.edges)
        }
        assert not flat
        assert len(bodies) == 1

    (project.root / "other.txt").write_text("good, edited")
    assert project.run("-n", "2") == (0, 2)
    (project.root / "other.txt").write_text("bad")
    assert project.run("-n", "2") == (1, 2)


@pytest.mark.parametrize("version", ["1.8.0", "1.8.9", "", "two"])
def test_nothing_is_reused_from_a_service_below_1_9(project, version):
    if not project.service:
        pytest.skip("needs a service that can be told its version")
    project.write("data.txt", "good")
    project.write(
        "test_a.py",
        """
        from pathlib import Path

        def test_one():
            record()
            assert Path("data.txt").read_text().strip() == "good"
        """,
    )
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)

    project.service.version = version
    project.service.verifies_groups = False

    # An unchanged tree runs again rather than trust answers it cannot check.
    assert project.run() == (0, 1)
    assert any("is below 1.9.0" in line for line in project.output)
    (project.root / "data.txt").write_text("bad")
    assert project.run() == (1, 1)


@pytest.mark.parametrize(
    ("ignored", "module"),
    [("local_settings.py", "local_settings"), ("generated/", "generated")],
)
def test_an_ignored_module_that_appears_later_reruns_the_test(project, ignored, module):
    project.write(".gitignore", f"__pycache__/\n{ignored}\n")
    project.write(
        "test_a.py",
        f"try:\n    import {module}\nexcept ImportError:\n    {module} = None\n"
        f"\n\ndef test_absent():\n    record()\n    assert {module} is None\n",
    )
    assert project.run() == (0, 1)

    target = project.root / (ignored if module == "local_settings" else ignored)
    if module == "generated":
        target.mkdir()
        target = target / "__init__.py"
    target.write_text("VALUE = 1\n")

    assert project.run() == (1, 1)


def test_an_edit_elsewhere_keeps_an_optional_import_reused(project):
    project.write(
        "test_a.py",
        "try:\n    import optional\nexcept ImportError:\n    optional = None\n"
        "\n\ndef test_absent():\n    record()\n    assert optional is None\n",
    )
    project.write("notes.md", "one")
    assert project.run() == (0, 1)

    project.write("notes.md", "two")

    assert project.run() == (0, 0)


@pytest.mark.parametrize("appears", ["installed", "in the checkout"])
@pytest.mark.parametrize("where", ["module", "test body"])
def test_a_missing_module_that_gets_installed_reruns_the_test(
    project, tmp_path_factory, monkeypatch, where, appears
):
    installed = tmp_path_factory.mktemp("installed")
    monkeypatch.syspath_prepend(str(installed))
    monkeypatch.setenv("PYTHONPATH", str(installed), prepend=os.pathsep)
    attempt = "try:\n    import absentlib\nexcept ImportError:\n    absentlib = None\n"
    if where == "module":
        source = (
            attempt
            + "\n\ndef test_absent():\n    record()\n    assert absentlib is None\n"
        )
    else:
        source = (
            "def test_absent():\n    record()\n"
            + textwrap.indent(attempt, "    ")
            + "    assert absentlib is None\n"
        )
    project.write("test_a.py", source)
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)

    target = installed if appears == "installed" else project.root
    (target / "absentlib.py").write_text("VALUE = 1\n")
    importlib.invalidate_caches()

    assert project.run() == (1, 1)


@pytest.mark.parametrize(
    "added", ["notes.md", "docs/readme.txt", "another.py", "pkg/extra.py"]
)
def test_an_unrelated_new_file_keeps_optional_imports_reused(project, added):
    project.write("pkg/__init__.py", "")
    project.write(
        "test_a.py",
        "".join(
            f"try:\n    import optional{n}\nexcept ImportError:\n    optional{n} = None\n"
            for n in range(3)
        )
        + "".join(
            f"\n\ndef test_{n}():\n    record()\n    assert optional{n} is None\n"
            for n in range(3)
        ),
    )
    assert project.run() == (0, 3)
    assert project.run() == (0, 0)

    project.write(added, "VALUE = 1\n")

    assert project.run() == (0, 0)


@pytest.mark.parametrize(
    "appearing", ["optional/__init__.py", "optional/VALUE.py", "optional.py"]
)
def test_each_way_a_module_can_appear_reruns_the_test(project, appearing):
    project.write("optional/.keep", "")
    project.write(
        "test_a.py",
        "try:\n    from optional import VALUE\nexcept ImportError:\n    VALUE = None\n"
        "\n\ndef test_a():\n    record()\n    assert VALUE is None\n",
    )
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)

    project.write(appearing, "VALUE = 1\n")

    code, ran = project.run()
    assert ran == 1
