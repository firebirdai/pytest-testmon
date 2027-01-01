"""What every test uses: a temporary directory, the real `pytest` command and a real server.

From costs.md, "How the numbers are counted":

> A cost is checked on that line, as a person reads it.
"""

import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from tests.support_proxy import Forwarder

CLIENT = "/client/bin"


@dataclass(frozen=True)
class Server:
    """Where the server is and the key of its project."""

    url: str
    api_key: str


@dataclass(frozen=True)
class Run:
    """What a person sees of one run: the printed output and the exit code."""

    code: int
    output: str

    @property
    def said(self) -> list[str]:
        """List the lines the plugin printed."""
        return [line for line in self.output.splitlines() if line.startswith("testtorrent:")]


@pytest.fixture(scope="session")
def server() -> Server:
    """Wait for the server to be ready and read its project key."""
    url = os.environ["TESTTORRENT_URL"]
    deadline = time.monotonic() + 120
    while True:
        try:
            with urllib.request.urlopen(f"{url}/readyz", timeout=5):
                break
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)
    return Server(url, Path(os.environ["TESTTORRENT_API_KEY_FILE"]).read_text().strip())


@dataclass(frozen=True)
class Project:
    """One temporary project directory; its marker keeps its facts apart from every other test's."""

    path: Path
    server: Server
    marker: str

    def write(self, name: str, text: str) -> Path:
        """Write one file; a Python file also states the project's marker."""
        path = self.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{text}\nPROJECT_MARKER = {self.marker!r}\n" if name.endswith(".py") else text)
        return path

    def copy(self, name: str) -> "Project":
        """Copy the files to another directory, as another pull request's machine would hold them."""
        path = self.path.parent / name
        shutil.copytree(self.path, path, ignore=shutil.ignore_patterns("__pycache__"))
        return Project(path, self.server, self.marker)

    @property
    def ran(self) -> list[str]:
        """List what the tests noted when they ran, in every copy of this test."""
        log = self.path.parent / "ran.log"
        return log.read_text().split() if log.is_file() else []

    def noting(self, name: str, body: str = "pass") -> str:
        """Give the source of a test that notes it ran, then does its body."""
        log = str(self.path.parent / "ran.log")
        return f"def {name}():\n    with open({log!r}, 'a') as log:\n        log.write({name!r} + '\\n')\n    {body}\n\n\n"

    def pytest(self, *arguments: str, **environment: str) -> Run:
        """Run the real `pytest` command here, with the plugin installed."""
        env = {
            "PATH": f"{CLIENT}:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(self.path.parent),
            "PYTHONDONTWRITEBYTECODE": "1",
            "TESTTORRENT_URL": self.server.url,
            "TESTTORRENT_API_KEY": self.server.api_key,
            **environment,
        }
        done = subprocess.run(
            [f"{CLIENT}/pytest", "-p", "no:cacheprovider", *arguments],
            cwd=self.path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        return Run(done.returncode, done.stdout + done.stderr)


@pytest.fixture
def project(tmp_path: Path, server: Server) -> Project:
    """Give the test an empty directory with its own pytest configuration."""
    made = Project(tmp_path / "project", server, uuid.uuid4().hex)
    made.path.mkdir()
    made.write("pytest.ini", "[pytest]\n")
    return made


@pytest.fixture
def proxy(server: Server) -> Iterator[Forwarder]:
    """Give a forwarder in front of the server that the test can break."""
    made = Forwarder(server.url)
    yield made
    made.server.shutdown()
