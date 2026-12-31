import subprocess
import sys

import pytest

from tests.graph_project import Project
from tests.graph_service import GraphService

pytest_plugins = ("pytester", "tests.graph_project")
FLAGS = ("-p", "testtorrent.plugin", "-p", "no:cacheprovider", "--testtorrent", "-q")


class Checkout(Project):
    def __init__(self, pytester, service):
        super().__init__(pytester, service, service.url)
        self.write(
            "pytest.ini",
            f"[pytest]\ntesttorrent_url = {service.url}\ntesttorrent_deadline = 3\n",
        )

    def commit(self):
        if not (self.root / ".git").exists():
            subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def run(self, *arguments, timeout=120):
        """The exit code and how many marked bodies ran."""
        self.marker.unlink(missing_ok=True)
        self.commit()
        result = self.pytester.runpytest_subprocess(*FLAGS, *arguments, timeout=timeout)
        self.output = "\n".join(result.outlines + result.errlines)
        ran = len(self.marker.read_text().split()) if self.marker.exists() else 0
        return result.ret, ran

    def start(self, *arguments):
        """One job, as a command of its own."""
        return subprocess.Popen(
            [sys.executable, "-m", "pytest", *FLAGS, *arguments],
            cwd=self.root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )


@pytest.fixture
def checkout(project, monkeypatch, tmp_path):
    """``project`` supplies the environment; the service and ini here are fresh."""
    service = GraphService()
    monkeypatch.setenv("TESTTORRENT_API_KEY", "key")
    monkeypatch.setenv("IMPORTED", str(tmp_path / "imported"))
    pytester = project.pytester
    project.root.rename(project.root.with_name("unused"))
    try:
        checkout = Checkout(pytester, service)
        monkeypatch.chdir(checkout.root)
        yield checkout
    finally:
        service.close()


@pytest.fixture
def imported(tmp_path):
    """The (module, process) pairs imported since the last call."""

    def take():
        log = tmp_path / "imported"
        lines = log.read_text().splitlines() if log.exists() else []
        log.write_text("")
        return [line.split() for line in lines]

    return take
