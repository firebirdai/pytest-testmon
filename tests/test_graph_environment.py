"""Files inside the environment that no distribution owns, as `uv venv` leaves them."""

import shutil
import site
import sys
import venv
from pathlib import Path

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

# The shape of the hook `uv venv` writes: it runs on every later import.
FINDER = """\
import sys


class _Finder:
    def find_spec(self, fullname, path=None, target=None):
        return None


sys.meta_path.insert(0, _Finder())
"""


@pytest.fixture
def environment(project, tmp_path_factory, monkeypatch):
    """A venv of its own that borrows this one's packages; returns its site-packages."""
    directory = tmp_path_factory.mktemp("venv")
    venv.EnvBuilder(with_pip=False, symlinks=True).create(directory)
    version = f"python{sys.version_info[0]}.{sys.version_info[1]}"
    packages = directory / "lib" / version / "site-packages"
    borrowed = [path for path in site.getsitepackages() if Path(path).is_dir()]
    (packages / "_borrowed.pth").write_text(
        "".join(f"import site; site.addsitedir({path!r})\n" for path in borrowed)
    )
    (packages / "_virtualenv.py").write_text(FINDER)
    (packages / "_virtualenv.pth").write_text("import _virtualenv\n")
    python = str(directory / "bin" / "python")
    monkeypatch.setattr(
        project.pytester, "_getpytestargs", lambda: (python, "-mpytest")
    )
    return packages


def checkout(project):
    project.write("calc.py", "LIMIT = 1\n")
    project.write(
        "test_a.py",
        """
        def test_a():
            record()
            from calc import LIMIT
            assert LIMIT == 1
        """,
    )


@pytest.mark.parametrize("arguments", [(), ("-n", "2")], ids=["serial", "xdist"])
def test_the_environment_hook_does_not_keep_a_test_from_being_reused(
    project, environment, arguments
):
    checkout(project)
    assert project.run(*arguments) == (0, 1)
    assert project.run(*arguments) == (0, 0)
    project.edit("calc.py", "LIMIT = 1", "LIMIT = 2")
    assert project.run(*arguments) == (1, 1)


@pytest.mark.parametrize(
    "name", ["_virtualenv.py", "sitecustomize.py", "extra.pth", "loose/__init__.py"]
)
def test_a_changed_file_that_nothing_owns_reruns_the_tests(project, environment, name):
    checkout(project)
    path = environment / name
    path.parent.mkdir(exist_ok=True)
    before = FINDER if name == "_virtualenv.py" else "import sys\n"
    path.write_text(before)
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)
    path.write_text(before + "import os\n")
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)


def test_a_loose_module_that_a_test_runs_is_fingerprinted(project, environment):
    (environment / "vendored.py").write_text("def limit():\n    return 1\n")
    project.write(
        "test_a.py",
        """
        import vendored

        def test_a():
            record()
            assert vendored.limit() == 1
        """,
    )
    assert project.run() == (0, 1)
    assert project.run() == (0, 0)
    (environment / "vendored.py").write_text("def limit():\n    return 2\n")
    assert project.run() == (1, 1)


def install(packages, name, version, limit):
    """What an installer leaves: the files, and a RECORD that owns them."""
    (packages / name).mkdir(exist_ok=True)
    (packages / name / "__init__.py").write_text(
        f"LIMIT = {limit}\n\n\ndef limit():\n    return LIMIT\n"
    )
    for stale in packages.glob(f"{name}-*.dist-info"):
        shutil.rmtree(stale)
    information = packages / f"{name}-{version}.dist-info"
    information.mkdir()
    (information / "METADATA").write_text(f"Name: {name}\nVersion: {version}\n")
    (information / "RECORD").write_text(
        f"{name}/__init__.py,sha256={version},1\n{information.name}/METADATA,,\n"
    )


AT_MODULE_LEVEL = """
import vendor_limit

def test_a():
    record()
    assert vendor_limit.LIMIT

def test_b():
    record()
    assert vendor_limit.limit()
"""
INSIDE_THE_TEST = """
def test_a():
    record()
    import vendor_limit
    assert vendor_limit.LIMIT

def test_b():
    record()
    import vendor_limit
    assert vendor_limit.LIMIT
"""


@pytest.mark.parametrize(
    "source", [AT_MODULE_LEVEL, INSIDE_THE_TEST], ids=["module", "test"]
)
def test_importing_an_installed_package_is_a_dependency_on_its_record(
    project, environment, source
):
    install(environment, "vendor_limit", "1.0", 1)
    project.write("test_a.py", source)
    assert project.run() == (0, 2)
    assert project.run() == (0, 0)
    install(environment, "vendor_limit", "2.0", 2)
    assert project.run() == (0, 2)


def test_a_later_file_importing_the_same_package_depends_on_it_too(
    project, environment
):
    install(environment, "vendor_limit", "1.0", 1)
    project.write("test_a.py", AT_MODULE_LEVEL)
    project.write("test_b.py", AT_MODULE_LEVEL)
    assert project.run() == (0, 4)
    assert project.run() == (0, 0)
    install(environment, "vendor_limit", "2.0", 2)
    assert project.run() == (0, 4)
