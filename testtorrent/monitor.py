"""Names asked for and, from 3.12, functions that ran. It only watches."""

import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import CodeType, FrameType

_ENVIRON = type(os.environ)
_ASK = _ENVIRON.__getitem__.__code__
_LIST = (_ENVIRON.__iter__.__code__, _ENVIRON.__len__.__code__)
# pytest sets this one itself for each test.
_OWN = {"PYTEST_CURRENT_TEST"}
_TOOLS = (3, 4)
# Below 3.12 there is no sys.monitoring: no function is named, so a file is consumed whole.
PRECISE = sys.version_info >= (3, 12)
_THREAD = threading.Thread._bootstrap_inner.__code__
# Asked about by a forked process that reads the environment, so that the file trace says so.
FORKED = "/testtorrent-environment-read-by-a-forked-process"
_STATS = (os.stat, os.lstat)
# Frames whose read of a source file is an import, not a read of its text.
_IMPORTERS = ("importlib._bootstrap_external>", "_pytest/assertion/rewrite.py")


@dataclass
class Seen:
    """Names of one question; grows with what that question ran."""

    functions: dict[str, set[str]] = field(default_factory=dict)
    imported: set[str] = field(default_factory=set)
    read: set[str] = field(default_factory=set)
    listed: set[str] = field(default_factory=set)
    environment: set[str] = field(default_factory=set)
    whole_environment: bool = False
    # Below 3.12: threads this watch saw start, and whether someone else took the profiler.
    threads: int = 0
    interfered: bool = False


class Monitor:
    """One active watch; the audit hook it needs stays installed and idle."""

    active: "Monitor | None" = None
    hooked = False

    def __init__(self, tool: int, root: Path, sites: Sequence[str]) -> None:
        self.tool = tool
        self.prefix = f"{root}{os.sep}"
        self.sites = tuple(sites)
        self.seen = Seen()
        self.process = os.getpid()

    @staticmethod
    def start(root: Path, sites: Sequence[str]) -> "Monitor | None":
        """None when someone else holds what this would need."""
        if PRECISE:
            tool = next((t for t in _TOOLS if sys.monitoring.get_tool(t) is None), None)
            if tool is None:
                return None
        elif sys.getprofile() or threading.getprofile():
            return None
        else:
            tool = 0
        if not Monitor.hooked:
            sys.addaudithook(_audit)
            Monitor.hooked = True
        monitor = Monitor(tool, root, sites)
        if PRECISE:
            monitoring = sys.monitoring
            monitoring.use_tool_id(tool, "testtorrent")
            monitoring.register_callback(tool, monitoring.events.PY_START, monitor._started)
            monitoring.register_callback(tool, monitoring.events.CALL, monitor._called)
            monitoring.set_events(tool, monitoring.events.PY_START | monitoring.events.CALL)
            monitoring.restart_events()
        else:
            # Filling an empty slot, emptied again by `stop`.
            threading.setprofile(monitor._profiled)
            sys.setprofile(monitor._profiled)
        Monitor.active = monitor
        return monitor

    def stop(self) -> Seen:
        Monitor.active = None
        if PRECISE:
            monitoring = sys.monitoring
            monitoring.set_events(self.tool, 0)
            monitoring.register_callback(self.tool, monitoring.events.PY_START, None)
            monitoring.register_callback(self.tool, monitoring.events.CALL, None)
            monitoring.free_tool_id(self.tool)
        else:
            if sys.getprofile() != self._profiled or threading.getprofile() != self._profiled:
                self.seen.interfered = True
            sys.setprofile(None)
            threading.setprofile(None)
        return self.seen

    def _profiled(self, frame: FrameType, event: str, argument: object) -> None:
        if event == "call" and (frame.f_code is _ASK or frame.f_code in _LIST):
            self._environment(frame.f_code, frame)

    def _environment(self, code: CodeType, frame: FrameType) -> None:
        if os.getpid() != self.process:
            try:
                os.stat(FORKED)
            except OSError:
                pass
        if code in _LIST:
            self.seen.whole_environment = True
            return
        key = frame.f_locals.get("key")
        if isinstance(key, str | bytes) and os.fsdecode(key) not in _OWN:
            self.seen.environment.add(os.fsdecode(key))

    def _called(self, code: CodeType, offset: int, function: object, argument: object) -> object:
        """A `stat` of a project source by the question's own code reads that whole file."""
        if not any(function is stat for stat in _STATS):
            return sys.monitoring.DISABLE
        if isinstance(argument, str | os.PathLike):
            path = os.path.abspath(os.fsdecode(argument))
            if path.endswith(".py") and not _importing():
                self.seen.read.add(path)
        return None

    def _started(self, code: CodeType, offset: int) -> object:
        if code is _ASK or code in _LIST:
            self._environment(code, sys._getframe(1))
            return None
        file = code.co_filename
        if file.startswith(self.prefix) and not file.startswith(self.sites):
            names = self.seen.functions.setdefault(file, set())
            if code.co_name == "<module>":
                self.seen.imported.add(file)
            else:
                names.add(code.co_qualname)
        return sys.monitoring.DISABLE


def _audit(event: str, arguments: tuple[object, ...]) -> None:
    monitor = Monitor.active
    if monitor is not None and event == "sys.setprofile" and not PRECISE:
        # A new thread taking this watch's profiler is counted; any other change hides reads.
        if sys._getframe(1).f_code is _THREAD and threading.getprofile() == monitor._profiled:
            monitor.seen.threads += 1
        else:
            monitor.seen.interfered = True
    if monitor is None or event not in ("open", "os.listdir", "os.scandir"):
        return
    path = arguments[0] if arguments else None
    if not isinstance(path, str):
        return
    if event == "open":
        if path.endswith(".py") and not _importing():
            monitor.seen.read.add(os.path.abspath(path))
    elif os.path.abspath(path) in monitor.sites and not _importing():
        monitor.seen.listed.add(os.path.abspath(path))


def _importing() -> bool:
    """Whether the nearest frame outside pathlib belongs to the importer."""
    frame = sys._getframe(2)
    while frame is not None and "pathlib" in frame.f_code.co_filename:
        frame = frame.f_back
    return frame is not None and frame.f_code.co_filename.endswith(_IMPORTERS)
