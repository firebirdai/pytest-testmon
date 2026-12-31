import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest

from tests.testtorrent.server import Server, Wire

pytest_plugins = ("pytester",)
FLAGS = ("-p", "testtorrent.plugin", "-p", "no:cacheprovider", "--testtorrent", "-q")
REPOSITORY = Path(__file__).resolve().parents[2]


class Checkout:
    def __init__(self, pytester, wire):
        self.pytester = pytester
        # pytester puts a new basetemp next to the checkout on every run.
        self.root = pytester.path / "checkout"
        self.root.mkdir()
        self.service = wire
        self.marker = pytester.path.parent / f"{pytester.path.name}.ran"
        self.write(
            "pytest.ini",
            f"[pytest]\ntesttorrent_url = {wire.url}\ntesttorrent_deadline = 10\n",
        )
        self.write(".gitignore", "__pycache__/\n.pytest_cache/\n")

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        lines = source.lstrip("\n").splitlines()
        margin = min(
            (len(line) - len(line.lstrip()) for line in lines if line.strip()),
            default=0,
        )
        text = "\n".join(line[margin:] for line in lines) + "\n"
        if "record()" in text:
            text += (
                "\n\ndef record():\n"
                f"    open({str(self.marker)!r}, 'a').write('ran\\n')\n"
            )
        if name.endswith(".py"):
            text = f"_CASE = {uuid4().hex!r}\n" + text
        path.write_text(text)

    def edit(self, name, old, new):
        path = self.root / name
        text = path.read_text()
        assert text.count(old) == 1
        path.write_text(text.replace(old, new))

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


@pytest.fixture(scope="session")
def server():
    server = Server()
    yield server
    server.close()


@pytest.fixture
def checkout(server, pytester, monkeypatch, tmp_path):
    """A scratch checkout sharing with a project of its own."""
    monkeypatch.setenv("TESTTORRENT_API_KEY", server.project())
    monkeypatch.setenv("IMPORTED", str(tmp_path / "imported"))
    monkeypatch.setenv(
        "PYTHONPATH",
        os.pathsep.join(
            filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH", "")])
        ),
    )
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.delenv("PROBE_VALUE", raising=False)
    wire = Wire(server.url)
    try:
        checkout = Checkout(pytester, wire)
        monkeypatch.chdir(checkout.root)
        yield checkout
    finally:
        wire.close()


@pytest.fixture
def imported(tmp_path):
    """The (module, process) pairs imported since the last call."""

    def take():
        log = tmp_path / "imported"
        lines = log.read_text().splitlines() if log.exists() else []
        log.write_text("")
        return [line.split() for line in lines]

    return take
