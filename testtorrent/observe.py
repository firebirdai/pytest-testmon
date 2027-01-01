"""Watch what one question consumed: its file trace, the functions it ran and the names it asked for."""

import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from testtorrent.consumed import from_trace
from testtorrent.monitor import FORKED as _FORKED
from testtorrent.monitor import PRECISE, Monitor, Seen
from testtorrent.split import ALWAYS_BOUND, MODULE, split_python
from testtorrent.packages import package_slots, site_directories
from testtorrent.trace import Tracer, alive
from testtorrent.types import Consumption

_ALIVE = "thread or process still alive"
# What decides which tests run and how, read by pytest before anything watches.
_PYTEST_ENVIRONMENT = (
    "PYTEST_ADDOPTS",
    "PYTEST_PLUGINS",
    "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
    "PYTHONPATH",
    "PYTHONWARNINGS",
    "PYTHONHASHSEED",
    "PYTHONOPTIMIZE",
)
# What pytest reads before anything can be watched.
_CONFIGURATION = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")



class Observer:
    """Holds the root."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def watch(self) -> "_Watch":
        """Watch this process until closed; one watch at a time in a process."""
        before = alive()
        tracer = Tracer.attach()
        started = 0
        if isinstance(tracer, Tracer):
            started = _now(tracer.directory / "started")
            # Looked for under the trace, so each is consumed whole, or as absent.
            for name in _CONFIGURATION:
                _touch(str(self._root / name))
        monitor = Monitor.start(self._root, site_directories())
        return _Watch(self._root, before, started, tracer, monitor)


@dataclass
class _Watch:
    """Holds one question's inherited and seen names."""

    root: Path
    before: frozenset[str]
    started: int
    tracer: Tracer | str
    monitor: Monitor | None

    def close(self) -> Consumption:
        seen = self.monitor.stop() if self.monitor else None
        if isinstance(self.tracer, str):
            return Consumption(not_shared=self.tracer)
        try:
            _settle(sum(name.startswith("thread ") for name in self.before))
            trace = self.tracer.detach()
            if alive() - self.before:
                return Consumption(not_shared=_ALIVE)
            if seen is None:
                return Consumption(not_shared="no function monitoring")
            text = trace.read_text(errors="replace")
            if _FORKED in text:
                return Consumption(not_shared="environment read by a forked process")
            if not PRECISE:
                if seen.interfered or text.count("CLONE_THREAD") > seen.threads:
                    return Consumption(not_shared="environment reads of a thread unseen")
            read = from_trace(str(self.root), text, tuple(_bound()))
        finally:
            self.tracer.discard()
        if read.not_shared:
            return Consumption(not_shared=read.not_shared)
        if self._changed(read.slots):
            return Consumption(not_shared="a file changed while the question ran")
        return self._consumption(read.slots, list(read.installed), seen)

    def _changed(self, slots: dict[str, bool]) -> bool:
        """Whether a consumed file's content is no longer what the question may have read."""
        for slot, present in slots.items():
            if slot.startswith("file:") and present and not _compiled(slot):
                if os.stat(self.root / slot[5:]).st_ctime_ns >= self.started:
                    return True
        return False

    def _consumption(
        self, slots: dict[str, bool], installed: list[str], seen: Seen
    ) -> Consumption:
        packages = package_slots(installed)
        if packages is None:
            return Consumption(not_shared="a file of no package")
        if seen.whole_environment:
            return Consumption(not_shared="whole environment listed")
        sites = site_directories()
        if any(os.path.abspath(d) not in sites for d in seen.listed):
            return Consumption(not_shared="a listing outside the root")
        parts, whole = self._parts(seen)
        facts: list[dict[str, str]] = []
        for slot, present in slots.items():
            kind, _, path = slot.partition(":")
            # Compiled files are made from a source that is consumed itself.
            if _compiled(slot) or slot in whole:
                continue
            if kind == "file":
                kind = "read" if present else "absent"
            facts.append({"kind": kind, "path": path})
        facts += parts
        names = [*packages, *ALWAYS_BOUND]
        names += [f"env:{name}" for name in (*seen.environment, *_PYTEST_ENVIRONMENT)]
        for slot in names:
            kind, _, name = slot.partition(":")
            facts.append({"kind": kind, "name": name})
        unique = {json.dumps(e, sort_keys=True): e for e in facts}
        return Consumption(tuple(unique[key] for key in sorted(unique)))

    def _parts(self, seen: Seen) -> tuple[list[dict[str, str]], set[str]]:
        """Each part that ran with its content, and the file slots those parts stand in for."""
        parts: list[dict[str, str]] = []
        replaced: set[str] = set()
        for file, names in seen.functions.items():
            relative = Path(file).relative_to(self.root).as_posix()
            try:
                known = split_python(Path(file).read_bytes())
            except (OSError, SyntaxError, ValueError):
                continue
            for name in names:
                slot = f"python-function:{name.split('.<locals>')[0]}"
                if slot in known:
                    parts.append(_part(relative, slot))
            # Only an import seen here, and no read of its text, narrows a whole file.
            if file in seen.imported and file not in seen.read:
                parts.append(_part(relative, MODULE))
                replaced.add(f"file:{relative}")
        return parts, replaced


def _part(file: str, slot: str) -> dict[str, str]:
    kind, _, name = slot.partition(":")
    return {"kind": "part", "slot": f"{kind}:{file}:{name}"}


def _settle(threads: int) -> None:
    """Give a joined thread the moment it takes to leave; one that stays is found alive."""
    deadline = time.monotonic() + 0.1
    # A task directory has two links besides one for each thread.
    while os.stat("/proc/self/task").st_nlink - 2 > threads and time.monotonic() < deadline:
        time.sleep(0.001)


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


def _compiled(slot: str) -> bool:
    return "__pycache__/" in slot and slot.endswith(".pyc")


def _bound() -> list[str]:
    """Directories whose files every answer binds: the interpreter and the system."""
    system = ["/usr", "/lib", "/lib64", "/etc/ld.so.cache", "/etc/localtime"]
    devices = ["/etc/locale.alias", "/dev/null", "/dev/urandom"]
    # Line editing, which pytest loads before it collects; no outcome under capture depends on it.
    terminal = ["/etc/inputrc", "/etc/terminfo"]
    terminal += [os.path.expanduser(f"~/{name}") for name in (".inputrc", ".terminfo")]
    # `os.fork` reads this process's own status to count its threads.
    own = f"/proc/{os.getpid()}/stat"
    # An editable install of this client puts its own directory on the import path.
    client = str(Path(__file__).resolve().parents[1])
    interpreter = {sys.base_prefix, sys.prefix, sys.exec_prefix}
    return sorted({*interpreter, client, *system, *devices, *terminal, own})
