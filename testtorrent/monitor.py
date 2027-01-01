"""The environment names one question asked for and the package directories it listed. It only watches."""

import linecache
import os
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

_ENVIRON = type(os.environ)
# pytest sets this one itself for each test.
_OWN = {"PYTEST_CURRENT_TEST"}
# Asked about by a forked process that reads the environment, so that the file trace says so.
FORKED = "/testtorrent-environment-read-by-a-forked-process"
# Frames that only pass a file on for whoever called them.
_HELPERS = (
    "/pathlib",
    "/linecache.py",
    "/tokenize.py",
    "/inspect.py",
    "/traceback.py",
    "<frozen codecs>",
    "<frozen io>",
    "testtorrent/monitor.py",
)
# Frames that read a source to load, measure or report it: its blocks stand for what they read.
_TOOLS = ("<frozen importlib", "_pytest/assertion/rewrite.py", "_pytest/_code/", "/coverage/", "/testmon/")
# Frames whose listing of a directory is an import.
_IMPORTERS = ("importlib._bootstrap_external>", "_pytest/assertion/rewrite.py")


@dataclass
class Seen:
    """Names of one question; grows with what that question asked."""

    listed: set[str] = field(default_factory=set)
    environment: set[str] = field(default_factory=set)
    whole_environment: bool = False
    # Native code was called, or the environment read past the interpreter's mapping.
    native: bool = False
    # Opens by tools, and files anyone else read, by real path.
    tool_opens: Counter[str] = field(default_factory=Counter)
    data: set[str] = field(default_factory=set)


class _Past(dict):
    """The environment's own dictionaries: a read that is not `os`'s went past every lookup watched."""

    def _seen(self) -> None:
        if Monitor.active and not sys._getframe(2).f_code.co_filename.endswith(("os.py", "<frozen os>")):
            Monitor.active.seen.native = True

    def __getitem__(self, key: object) -> object:
        self._seen()
        return super().__getitem__(key)

    def __contains__(self, key: object) -> bool:
        self._seen()
        return super().__contains__(key)

    def __iter__(self):
        self._seen()
        return super().__iter__()

    def get(self, key: object, default: object = None) -> object:
        self._seen()
        return super().get(key, default)

    def keys(self):
        self._seen()
        return super().keys()

    def items(self):
        self._seen()
        return super().items()

    def values(self):
        self._seen()
        return super().values()

    def copy(self) -> dict:
        self._seen()
        return dict(super().items())


class Monitor:
    """One active watch; the audit hook it needs stays installed and idle."""

    active: "Monitor | None" = None
    hooked = False

    def __init__(self, sites: Sequence[str]) -> None:
        self.sites = tuple(sites)
        self.seen = Seen()
        self.process = os.getpid()
        self._ask = _ENVIRON.__getitem__
        self._iter = _ENVIRON.__iter__
        self._len = _ENVIRON.__len__
        self._getlines = linecache.getlines
        self._data = os.environ._data
        self._posix = sys.modules["posix"].environ if "posix" in sys.modules else {}

    @staticmethod
    def start(sites: Sequence[str]) -> "Monitor":
        """Wrap the environment's lookups, which every thread and every `getenv` goes through."""
        if not Monitor.hooked:
            sys.addaudithook(_audit)
            Monitor.hooked = True
        monitor = Monitor(sites)

        def ask(environ: "os._Environ[str]", key: str) -> str:
            monitor._asked(key)
            return monitor._ask(environ, key)

        def names(environ: "os._Environ[str]"):
            monitor._listed()
            return monitor._iter(environ)

        def size(environ: "os._Environ[str]") -> int:
            monitor._listed()
            return monitor._len(environ)

        def lines(filename: str, module_globals: "dict[str, object] | None" = None) -> list[str]:
            # A source already cached is read with no open.
            if not _by_a_tool():
                monitor.seen.data.add(os.path.abspath(filename))
            return monitor._getlines(filename, module_globals)

        _ENVIRON.__getitem__, _ENVIRON.__iter__, _ENVIRON.__len__ = ask, names, size
        os.environ._data = os.environb._data = _Past(monitor._data)
        if "posix" in sys.modules:
            sys.modules["posix"].environ = _Past(monitor._posix)
        linecache.clearcache()
        linecache.getlines = lines
        Monitor.active = monitor
        return monitor

    def stop(self) -> Seen:
        Monitor.active = None
        linecache.getlines = self._getlines
        # What the test put stays; `os` wrote it into the stand-in.
        changed = dict.copy(os.environ._data)
        self._data.clear()
        self._data.update(changed)
        os.environ._data = os.environb._data = self._data
        if "posix" in sys.modules:
            sys.modules["posix"].environ = self._posix
        _ENVIRON.__getitem__, _ENVIRON.__iter__, _ENVIRON.__len__ = self._ask, self._iter, self._len
        return self.seen

    def _forked(self) -> None:
        if os.getpid() != self.process:
            try:
                os.stat(FORKED)
            except OSError:
                pass

    def _listed(self) -> None:
        self._forked()
        self.seen.whole_environment = True

    def _asked(self, key: object) -> None:
        self._forked()
        if isinstance(key, str | bytes) and os.fsdecode(key) not in _OWN:
            self.seen.environment.add(os.fsdecode(key))


def _audit(event: str, arguments: tuple[object, ...]) -> None:
    monitor = Monitor.active
    if monitor is not None and event.startswith("ctypes."):
        monitor.seen.native = True
    if monitor is not None and event == "open" and isinstance(arguments[0], str | bytes | os.PathLike):
        if _by_a_tool():
            # Not `realpath`: a system call for each part of each name, and the trace names what was asked for.
            monitor.seen.tool_opens[os.path.abspath(os.fsdecode(arguments[0]))] += 1
    if monitor is None or event not in ("os.listdir", "os.scandir"):
        return
    path = arguments[0] if arguments else None
    if isinstance(path, str) and os.path.abspath(path) in monitor.sites and not _importing():
        monitor.seen.listed.add(os.path.abspath(path))


def _by_a_tool() -> bool:
    """Whether the nearest frame that reads for itself is the importer's or a tool's."""
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        if not any(helper in name for helper in _HELPERS):
            return any(tool in name for tool in _TOOLS)
        frame = frame.f_back
    return False


def _importing() -> bool:
    """Whether the nearest frame outside pathlib belongs to the importer."""
    frame = sys._getframe(2)
    while frame is not None and "pathlib" in frame.f_code.co_filename:
        frame = frame.f_back
    return frame is not None and frame.f_code.co_filename.endswith(_IMPORTERS)
