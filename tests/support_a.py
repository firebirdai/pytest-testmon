"""What the tests of observation and granularity share: the numbers a person reads off the last line.

From costs.md, "How the numbers are counted":

> A cost is checked on that line, as a person reads it.
"""

import re

from tests.conftest import Project, Run


def computed(run: Run) -> int:
    """Read how many questions the last line says were computed."""
    found = re.search(r"computed ([\d,]+) questions", run.said[-1])
    assert found, run.output
    return int(found[1].replace(",", ""))


def passes(project: Project, *arguments: str, **environment: str) -> Run:
    """Run `pytest` and require that everything passed."""
    run = project.pytest(*arguments, **environment)
    assert run.code == 0, run.output
    assert not run.said[-1].endswith("not shared"), run.output
    return run


def uses(project: Project, name: str, imports: str, body: str) -> str:
    """Give a test file's source: module-level imports and one test that notes it ran."""
    return f"{imports}\n\n\n{project.noting(name, body)}"


def functions(project: Project, **returned: object) -> str:
    """Give a module of one function for each name, each returning its value."""
    made = "".join(f"def {name}():\n    return {value!r}\n\n\n" for name, value in returned.items())
    return f"MARK = {project.marker!r}\n\n\n{made}"
