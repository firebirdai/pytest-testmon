"""What the tests of peers share: runs in the background, gates between runs and the numbers of a line.

From conversation.md, "Start":

> When a peer starts a test and then stalls, another peer runs that test without waiting for it.
"""

import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from tests.conftest import Project, Run


def background(project: Project, *arguments: str, **environment: str) -> "Future[Run]":
    """Run `pytest` while the test goes on."""
    pool = ThreadPoolExecutor(max_workers=1)
    started = pool.submit(project.pytest, *arguments, **environment)
    pool.shutdown(wait=False)
    return started


def together(*projects: Project) -> list[Run]:
    """Run `pytest` in every directory at once."""
    barrier = threading.Barrier(len(projects))

    def run(project: Project) -> Run:
        """Wait for the others, then run."""
        barrier.wait()
        return project.pytest()

    with ThreadPoolExecutor(max_workers=len(projects)) as pool:
        return list(pool.map(run, projects))


class Proxy(Protocol):
    """What the `proxy` fixture gives: a forwarder between the client and the server that can break."""

    @property
    def url(self) -> str:
        """The address to set as TESTTORRENT_URL."""
        ...

    @property
    def lost(self) -> int:
        """Count the replies dropped so far."""
        ...

    def lose_reply(self, method: str, path: str) -> None:
        """Forward the next matching request, then close the connection in place of replying."""
        ...

    def cut(self, path: str) -> None:
        """Close every connection on a matching path, open streams too, and refuse new ones."""
        ...

    def restore(self) -> None:
        """Let matching requests through again."""
        ...

    def statuses(self, path: str) -> list[int]:
        """List the statuses replied on matching paths."""
        ...


class Retention(Protocol):
    """What the `retention` fixture gives: a server whose closed runs can be aged."""

    url: str
    api_key: str

    def after_fourteen_days(self) -> None:
        """Return once 14 days and a removal pass have gone by for every run closed so far."""
        ...


@dataclass(frozen=True)
class Gate:
    """A test that stalls the first time anyone runs it, until it is let go."""

    started: Path
    go: Path

    @classmethod
    def beside(cls, project: Project) -> "Gate":
        """Put the gate's files where no run's root holds them."""
        return cls(project.path.parent / "started", project.path.parent / "go")

    def test(self, project: Project, name: str) -> str:
        """Give the source of the stalling test."""
        return project.noting(
            name,
            "import os, time\n"
            "    try:\n"
            f"        os.close(os.open({str(self.started)!r}, os.O_CREAT | os.O_EXCL))\n"
            "    except FileExistsError:\n"
            "        return\n"
            "    until = time.monotonic() + 90\n"
            f"    while not os.path.exists({str(self.go)!r}) and time.monotonic() < until:\n"
            "        time.sleep(0.05)\n"
            "    time.sleep(2)",
        )

    def reached(self) -> None:
        """Wait until a run stands at the gate."""
        deadline = time.monotonic() + 120
        while not self.started.exists():
            assert time.monotonic() < deadline, "no run reached the gate"
            time.sleep(0.05)

    def open(self) -> None:
        """Let the stalled test end."""
        self.go.touch()


def fails_when(project: Project, name: str) -> tuple[str, Path]:
    """Give a test that fails once a file no root holds exists, and that file."""
    flag = project.path.parent / "flag"
    body = f"import os\n    assert not os.path.exists({str(flag)!r}), 'wrong rate'"
    return project.noting(name, body), flag


def dies_once(project: Project, name: str) -> str:
    """Give a test that kills the process running it the first time anyone runs it."""
    once = str(project.path.parent / "died")
    return project.noting(
        name,
        "import os, signal\n"
        "    try:\n"
        f"        os.close(os.open({once!r}, os.O_CREAT | os.O_EXCL))\n"
        "    except FileExistsError:\n"
        "        return\n"
        "    os.kill(os.getpid(), signal.SIGKILL)",
    )


def numbers(run: Run) -> dict[str, int]:
    """Read the four numbers of the last line."""
    found = re.search(
        r"computed ([\d,]+) questions, bound ([\d,]+) names, sent ([\d,]+) nodes, ([\d,]+) requests", run.said[-1]
    )
    assert found, run.output
    read = [int(number.replace(",", "")) for number in found.groups()]
    return dict(zip(("computed", "bound", "nodes", "requests"), read))
