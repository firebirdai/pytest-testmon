"""The size project in its three states, each run once with 16 peers on a Linux host."""

import os
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from size_proxy import Proxy, Request

from testtorrent.settings import cores

PEERS = 16
GENERATOR = Path(__file__).parent / "tools" / "generate_project.sh"


@dataclass(frozen=True)
class Run:
    started: float
    seconds: float
    status: int
    output: str
    requests: tuple[Request, ...]
    memory: dict[int, int]
    parent_memory: int

    @property
    def ensure(self) -> list[Request]:
        """The ensure step's requests: those of the first run opened."""
        first = next(r.run for r in self.requests if r.method == "PUT" and r.run)
        release = [r for r in self.requests if r.run == first]
        return [r for r in release if r.method != "DELETE"]

    @property
    def peers(self) -> list[list[Request]]:
        first = self.ensure[0].run
        runs = dict.fromkeys(r.run for r in self.requests if r.run not in ("", first))
        return [[r for r in self.requests if r.run == run] for run in runs]

    @property
    def first_start(self) -> float | None:
        starts = [r.at for r in self.requests if "/attempts/" in r.path]
        return min(starts) - self.started if starts else None

    @property
    def last_line(self) -> str:
        return self.output.strip().splitlines()[-1]


def _kilobytes(pid: int, name: str) -> int:
    try:
        status = Path(f"/proc/{pid}/status").read_text()
    except OSError:
        return 0
    return next(
        (int(v.split()[1]) for v in status.splitlines() if v.startswith(name)), 0
    )


def _children(pid: int) -> list[int]:
    try:
        return [int(c) for c in Path(f"/proc/{pid}/task/{pid}/children").read_text().split()]
    except OSError:
        return []


def _run(project: Path, proxy: Proxy, log: Path) -> Run:
    proxy.requests.clear()
    env = os.environ | {"TESTTORRENT_URL": proxy.url}
    started = time.monotonic()
    with log.open("w") as output:
        process = subprocess.Popen(
            ["pytest", "--testtorrent"], cwd=project, env=env, stdout=output, stderr=output
        )
        memory: dict[int, int] = {}
        parent = 0
        while process.poll() is None:
            parent = max(parent, _kilobytes(process.pid, "VmRSS"))
            for child in _children(process.pid):
                memory[child] = max(memory.get(child, 0), _kilobytes(child, "VmHWM"))
            time.sleep(0.05)
    seconds = time.monotonic() - started
    return Run(started, seconds, process.returncode, log.read_text(),
               tuple(proxy.requests), memory, parent)


@pytest.fixture(scope="module")
def states(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Run]]:
    assert cores() >= PEERS, f"size tests need {PEERS} cores for {PEERS} peers"
    base = tmp_path_factory.mktemp("size")
    project = base / "project"
    subprocess.run([GENERATOR, project], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", project], check=True)
    proxy = Proxy(os.environ["TESTTORRENT_URL"])
    taken = ["taskset", "-cp", ",".join(map(str, sorted(os.sched_getaffinity(0))[:PEERS]))]
    subprocess.run([*taken, str(os.getpid())], check=True, capture_output=True)
    runs = {"cold": _run(project, proxy, base / "cold.log")}
    runs["unchanged"] = _run(project, proxy, base / "unchanged.log")
    module = project / "src/d00/m0.py"
    module.write_text("def value():\n    return 0 + 0\n")
    runs["changed"] = _run(project, proxy, base / "changed.log")
    yield runs
    proxy.shutdown()
