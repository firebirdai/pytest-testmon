"""Watch what one question consumed inside the root: its file trace."""

import json
import os
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from testtorrent.binds import ALWAYS_BOUND
from testtorrent.consumed import Read, from_trace, source_of
from testtorrent.monitor import Monitor
from testtorrent.trace import Tracer
from testtorrent.types import Consumption

# What pytest reads before anything can be watched.
CONFIGURATION = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")


class Observer:
    """Holds the root."""

    def __init__(self, root: Path, omitted: tuple[str, ...]) -> None:
        self._root = root.resolve()
        self._omitted = omitted

    def watch(self) -> "_Watch":
        """Watch this process until closed; one watch at a time in a process."""
        # The trace follows what this process starts from now on, and nothing it had already.
        before = _children()
        early = _imported(self._root)
        tracer = Tracer.attach()
        started = 0
        if isinstance(tracer, Tracer):
            started = _now(tracer.directory / "started")
            # Looked for under the trace, so each is consumed whole, or as absent.
            for name in CONFIGURATION:
                _touch(str(self._root / name))
        return _Watch(self._root, self._omitted, before, started, tracer, Monitor.start(), early)


@dataclass
class _Watch:
    """Holds one question's inherited and seen names."""

    root: Path
    omitted: tuple[str, ...]
    before: bool
    started: int
    tracer: Tracer | str
    monitor: Monitor
    early: bool

    def close(self) -> Consumption:
        seen = self.monitor.stop()
        if isinstance(self.tracer, str):
            return Consumption(not_shared=self.tracer)
        try:
            if self.before:
                return Consumption(not_shared="a process started before the trace")
            # Threads and children still running are traced to here; what they read later decides nothing.
            trace = self.tracer.detach()
            if trace is None:
                return Consumption(not_shared="the file trace stopped early")
            imports = frozenset(os.path.abspath(entry) for entry in sys.path)
            read = from_trace(str(self.root), trace.read_text(errors="replace"), imports, self.omitted)
        finally:
            self.tracer.discard()
        if read.not_shared:
            return Consumption(not_shared=read.not_shared)
        wrote = tuple(sorted(read.wrote))
        if self.early:
            return Consumption(not_shared="project code was imported before anything watched", wrote=wrote)
        changed = self._changed(read.slots, read.wrote)
        if changed:
            return Consumption(not_shared=f"a file changed while the question ran: {changed}", wrote=wrote)
        # A read no tool accounts for is data, whoever made it: native code raises no audit event.
        root = f"{self.root}{os.sep}"
        tools: Counter[str] = Counter()
        for path, count in seen.tool_opens.items():
            # The event also comes before an open that fails, as of a compiled file that is not there.
            if path.startswith(root) and os.path.exists(path):
                tools[source_of(path[len(root) :])] += count
        data = {name for name, count in read.opens.items() if count > tools[name]}
        data |= {path[len(root) :] for path in seen.data if path.startswith(root)}
        made = tuple(sorted(read.made))
        return Consumption(_facts(read), data=frozenset(data), started=self.started, wrote=wrote, made=made)

    def _changed(self, slots: dict[str, bool], wrote: set[str]) -> str | None:
        """A consumed file someone else changed since the watch began. What the run wrote itself is its
        output: the input was what the tree held when the command started."""
        for slot, present in slots.items():
            path = slot[5:]
            if slot.startswith("file:") and present and path not in wrote:
                try:
                    if os.stat(self.root / path).st_ctime_ns >= self.started:
                        return path
                except OSError:
                    return path
        return None


def _facts(read: Read) -> tuple[dict[str, str], ...]:
    facts: list[dict[str, str]] = []
    for slot, present in read.slots.items():
        kind, _, path = slot.partition(":")
        if kind == "file":
            kind = "read" if present else "absent"
        facts.append({"kind": kind, "path": path})
    for slot in ALWAYS_BOUND:
        kind, _, name = slot.partition(":")
        facts.append({"kind": kind, "name": name})
    unique = {json.dumps(e, sort_keys=True): e for e in facts}
    return tuple(unique[key] for key in sorted(unique))


def _children() -> bool:
    """Whether this process already has child processes."""
    try:
        tasks = os.listdir("/proc/self/task")
        return any(Path(f"/proc/self/task/{task}/children").read_text().split() for task in tasks)
    except OSError:
        return False


def _now(marker: Path) -> int:
    """The time by the clock that stamps files."""
    handle = os.open(marker, os.O_CREAT | os.O_EXCL)
    try:
        return os.fstat(handle).st_ctime_ns
    finally:
        os.close(handle)


def _touch(path: str) -> None:
    try:
        os.close(os.open(path, os.O_RDONLY))
    except OSError:
        pass


def _imported(root: Path) -> bool:
    """Whether code of the root ran before anything watched it."""
    client = str(Path(__file__).resolve().parent) + os.sep
    for module in list(sys.modules.values()):
        path = os.path.abspath(getattr(module, "__file__", None) or os.sep)
        if path.startswith(f"{root}{os.sep}") and not path.startswith(client) and "-packages" not in path:
            return True
    return False
