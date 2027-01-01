"""What a person sees of observation leaving the libraries' classes alone.

From graph.md, "Limits of observation":

> Observation never replaces a class that code outside the plugin can see, because libraries such as pydantic tell classes apart by identity.
"""

from tests.conftest import Project
from tests.support_a import passes, uses


def test_when_a_pydantic_model_has_a_cached_property_the_run_imports_it_and_passes(project: Project) -> None:
    """A pydantic model with a `functools.cached_property` imports and passes under the plugin."""
    project.write(
        "models.py",
        "import functools\n\nimport pydantic\n\n\nclass Order(pydantic.BaseModel):\n    net: int = 1\n\n"
        "    @functools.cached_property\n    def gross(self):\n        return self.net * 2\n",
    )
    project.write("test_a.py", uses(project, "test_gross", "from models import Order", "assert Order().gross == 2"))
    passes(project)


def test_when_the_plugin_observes_functools_cached_property_stays_the_standard_class(project: Project) -> None:
    """While the plugin observes, `functools.cached_property` is the class the standard library made."""
    body = "assert functools.cached_property.__module__ == 'functools', functools.cached_property"
    project.write("test_a.py", uses(project, "test_class", "import functools", body))
    passes(project)


def test_when_what_a_cached_property_read_changes_the_next_run_runs_every_test_given_the_value(project: Project) -> None:
    """A value a `cached_property` holds is consumed by every test that is given it."""
    project.write("rate.txt", "1")
    project.write(
        "rates.py",
        "import functools\n\n\nclass Rates:\n    @functools.cached_property\n    def rate(self):\n"
        "        with open('rate.txt') as file:\n            return file.read()\n\n\nRATES = Rates()\n",
    )
    for name, test in (("test_a.py", "test_first"), ("test_b.py", "test_second")):
        project.write(name, uses(project, test, "from rates import RATES", "assert RATES.rate"))
    passes(project)
    project.write("rate.txt", "2")
    passes(project)
    assert project.ran == ["test_first", "test_second"] * 2


def test_when_project_code_runs_while_the_interpreter_shuts_down_nothing_is_raised(project: Project) -> None:
    """Code of the project that runs as the interpreter shuts down raises nothing from the plugin."""
    body = "assert LAST"
    keeps = (
        "class Last:\n    def __del__(self):\n        self.note()\n\n    def note(self):\n        pass\n\n\nLAST = Last()"
    )
    project.write("test_a.py", uses(project, "test_last", keeps, body))
    run = passes(project)
    assert "Exception ignored" not in run.output, run.output
