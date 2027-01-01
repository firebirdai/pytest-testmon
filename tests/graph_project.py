"""A scratch checkout that runs the real plugin against a graph service."""

import os
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest

from tests.graph_service import GraphService

REPOSITORY = Path(__file__).resolve().parents[1]


class Project:
    def __init__(self, pytester, service, url):
        self.pytester = pytester
        # pytester puts a new basetemp next to the checkout on every run.
        self.root = pytester.path / "checkout"
        self.root.mkdir()
        self.service = service
        self.url = url
        self.marker = pytester.path.parent / f"{pytester.path.name}.ran"
        self.write(
            "pytest.ini",
            f"[pytest]\ntmnet_url = {url}\ntesttorrent_retry_seconds = 0\n",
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

    def run(self, *arguments, timeout=None):
        """Return the exit code and how many marked bodies ran."""
        self.marker.unlink(missing_ok=True)
        if not (self.root / ".git").exists():
            subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        result = self.pytester.runpytest_subprocess(
            "-p",
            "no:cacheprovider",
            "--tmnet",
            "--tmnet-transport=v2",
            "-q",
            # Not DEBUG: pytest's live logging is not thread-safe (it swaps file
            # descriptors per record), and the upload threads log at that level.
            "--log-cli-level=INFO",
            *arguments,
            timeout=timeout,
        )
        self.output = result.outlines
        self.errors = result.errlines
        ran = len(self.marker.read_text().split()) if self.marker.exists() else 0
        return result.ret, ran


@pytest.fixture
def project(pytester, monkeypatch):
    monkeypatch.setenv(
        "PYTHONPATH",
        os.pathsep.join(
            filter(None, [str(REPOSITORY), os.environ.get("PYTHONPATH", "")])
        ),
    )
    key_file = os.environ.get("TESTMON_GRAPH_KEY_FILE")
    key = Path(key_file).read_text().strip() if key_file else "loopback"
    monkeypatch.setenv("TMNET_API_KEY", key)
    monkeypatch.setenv("PYTHONDONTWRITEBYTECODE", "1")
    monkeypatch.delenv("PROBE_VALUE", raising=False)
    # TESTMON_GRAPH_URL runs the same cases against a real service.
    external = os.environ.get("TESTMON_GRAPH_URL")
    service = None if external else GraphService()
    try:
        project = Project(pytester, service, external or service.url)
        monkeypatch.chdir(project.root)
        yield project
    finally:
        if service:
            service.close()
