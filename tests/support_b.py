"""The projects the fixture tests write: fixtures and tests that note that they ran.

From graph.md, "Fixtures":

> **A live resource is made and released together.** Set-up and clean-up run whenever any call under the fixture runs.
"""

from tests.conftest import Project


def note(project: Project, word: str) -> str:
    """Give one statement that notes a word, outside the project's directory."""
    log = str(project.path.parent / "ran.log")
    return f"with open({log!r}, 'a') as log: log.write({word!r} + '\\n')"


def session_fixture(project: Project, after: str = "pass") -> str:
    """Give a session fixture `seen` that notes its set-up and clean-up and judges what was appended."""
    return (
        "import pytest\n\n\n"
        "@pytest.fixture(scope='session')\n"
        "def seen():\n"
        f"    {note(project, 'up')}\n"
        "    calls = []\n"
        "    yield calls\n"
        f"    {note(project, 'down')}\n"
        f"    {after}\n"
    )


def appending(project: Project, name: str) -> str:
    """Give a test under `seen` that appends what `<name>.txt` holds."""
    return (
        f"def test_{name}(seen):\n"
        f"    {note(project, name)}\n"
        f"    with open('{name}.txt') as data: seen.append(data.read())\n\n\n"
    )
