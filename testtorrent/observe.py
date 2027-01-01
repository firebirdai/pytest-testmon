"""Watch what one question consumed: its file trace and the names it asked for."""

import json
import os
import re
import site
import sys
import sysconfig
from dataclasses import dataclass, replace
from pathlib import Path

from testtorrent.consumed import Read, from_trace
from testtorrent.monitor import FORKED as _FORKED
from testtorrent.binds import ALWAYS_BOUND, ENVIRONMENT
from testtorrent.monitor import Monitor, Seen
from testtorrent.packages import package_slots, site_directories
from testtorrent.trace import Tracer, alive
from testtorrent.trace import own as trace_directory
from testtorrent.types import Consumption

_LIBRARY = re.compile(r"\.so(\.[0-9]+)*$")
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
CONFIGURATION = ("pytest.toml", ".pytest.toml", "pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")



class Observer:
    """Holds the root."""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()

    def watch(self) -> "_Watch":
        """Watch this process until closed; one watch at a time in a process."""
        before = alive()
        early = _imported(self._root)
        tracer = Tracer.attach()
        started = 0
        if isinstance(tracer, Tracer):
            started = _now(tracer.directory / "started")
            # Looked for under the trace, so each is consumed whole, or as absent.
            for name in CONFIGURATION:
                _touch(str(self._root / name))
        monitor = Monitor.start(site_directories())
        return _Watch(self._root, before, started, tracer, monitor, early)


@dataclass
class _Watch:
    """Holds one question's inherited and seen names."""

    root: Path
    before: frozenset[str]
    started: int
    tracer: Tracer | str
    monitor: Monitor
    early: bool

    def close(self) -> Consumption:
        seen = self.monitor.stop()
        if isinstance(self.tracer, str):
            return Consumption(not_shared=self.tracer)
        try:
            # The trace follows what this process starts from now on, and nothing it had already.
            if any(name.startswith("process ") for name in self.before):
                return Consumption(not_shared="a process started before the trace")
            # Threads and children still running are traced to here; what they read later decides nothing.
            trace = self.tracer.detach()
            if trace is None:
                return Consumption(not_shared="the file trace stopped early")
            text = trace.read_text(errors="replace")
            if _FORKED in text:
                return Consumption(not_shared="environment read by a forked process")
            read = from_trace(str(self.root), text, _ignored(), _system())
        finally:
            self.tracer.discard()
        if read.not_shared:
            return Consumption(not_shared=read.not_shared)
        if self.early:
            return Consumption(not_shared="project code was imported before anything watched")
        if self._changed(read.slots, read.system):
            return Consumption(not_shared="a file changed while the question ran")
        # A read no tool accounts for is data, whoever made it: native code raises no audit event.
        root = str(self.root)
        data = {name for name, count in read.opens.items() if count > seen.tool_opens[f"{root}/{name}"]}
        data |= {path[len(root) + 1 :] for path in seen.data if path.startswith(root + "/")}
        consumption = self._consumption(read, seen)
        return replace(consumption, data=frozenset(data))

    def _changed(self, slots: dict[str, bool], system: dict[str, str]) -> bool:
        """Whether a consumed file's content is no longer what the question may have read."""
        for slot, present in slots.items():
            if slot.startswith("file:") and present and not _compiled(slot):
                if os.stat(self.root / slot[5:]).st_ctime_ns >= self.started:
                    return True
        for name, path in system.items():
            # The kernel stamps its own files when first looked at, so their times say nothing.
            if name.startswith("system:") and not path.startswith("/sys/") and os.path.isfile(path) and os.stat(path).st_ctime_ns >= self.started:
                return True
        return False

    def _consumption(self, read: Read, seen: Seen) -> Consumption:
        slots, installed = read.slots, list(read.installed)
        packages = package_slots(installed)
        if packages is None:
            return Consumption(not_shared="a file of no package")
        if seen.whole_environment:
            return Consumption(not_shared="whole environment listed")
        sites = site_directories()
        if any(os.path.abspath(d) not in sites for d in seen.listed):
            return Consumption(not_shared="a listing outside the root")
        facts: list[dict[str, str]] = []
        for slot, present in slots.items():
            kind, _, path = slot.partition(":")
            # Compiled files are made from a source that is consumed itself.
            if _compiled(slot):
                continue
            if kind == "file":
                kind = "read" if present else "absent"
            facts.append({"kind": kind, "path": path})
        names = [*packages, *ALWAYS_BOUND]
        names += [f"env:{name}" for name in (*seen.environment, *_PYTEST_ENVIRONMENT)]
        names += [f"package:{name}" for name in read.system]
        if seen.native or read.environment or _native(installed, slots):
            names.append(f"env:{ENVIRONMENT}")
        for slot in names:
            kind, _, name = slot.partition(":")
            facts.append({"kind": kind, "name": name})
        unique = {json.dumps(e, sort_keys=True): e for e in facts}
        return Consumption(tuple(unique[key] for key in sorted(unique)))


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


def _ignored() -> tuple[str, ...]:
    """What no answer names: bound by another value, or no input at all."""
    paths = sysconfig.get_paths()
    # The standard library is in the interpreter's value; the loader's cache only finds libraries.
    interpreter = [os.path.realpath(paths["stdlib"]), os.path.realpath(paths["platstdlib"])]
    bound = ["/etc/ld.so.cache", "/etc/localtime", "/dev/null", "/dev/urandom"]
    # `os.fork` reads this process's own status to count its threads.
    own = f"/proc/{os.getpid()}/stat"
    # An editable install of this client puts its own directory on the import path.
    client = str(Path(__file__).resolve().parents[1])
    return tuple(sorted({*interpreter, *bound, own, client, *trace_directory()}))


def _system() -> tuple[str, ...]:
    """Where a file outside the root is read and named with what this machine has there."""
    # How many processors there are, which numeric libraries read at import.
    system = ["/usr", "/lib", "/lib64", "/etc/locale.alias", "/sys/devices/system/cpu"]
    # Line editing, which pytest loads before it collects.
    terminal = ["/etc/inputrc", "/etc/terminfo"]
    terminal += [os.path.expanduser(f"~/{name}") for name in (".inputrc", ".terminfo")]
    interpreter = {sys.base_prefix, sys.prefix, sys.exec_prefix}
    # coverage resolves the user's install directory.
    user = site.getuserbase()
    # A venv marker is looked for beside this client's own directory.
    marker = str(Path(__file__).resolve().parents[2] / "pyvenv.cfg")
    return tuple(sorted({*interpreter, *system, *terminal, user, marker}))


def _imported(root: Path) -> bool:
    """Whether code of the root ran before anything watched it."""
    client = str(Path(__file__).resolve().parent) + os.sep
    for module in list(sys.modules.values()):
        path = os.path.abspath(getattr(module, "__file__", None) or os.sep)
        if path.startswith(f"{root}{os.sep}") and not path.startswith(client) and "-packages" not in path:
            return True
    return False


def _native(installed: list[str], slots: dict[str, bool]) -> bool:
    """Whether a shared library outside the interpreter and the watch's own was read."""
    read = [*installed, *(slot for slot, present in slots.items() if present and slot.startswith("file:"))]
    return any(_LIBRARY.search(path) and "-packages/coverage/" not in path for path in read)
