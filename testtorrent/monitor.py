"""The interpreter's monitoring: functions that ran and names asked for. It only watches."""

import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import CodeType

_ENVIRON = type(os.environ)
_ASK = _ENVIRON.__getitem__.__code__
_LIST = (_ENVIRON.__iter__.__code__, _ENVIRON.__len__.__code__)
# pytest sets this one itself for each test.
_OWN = {"PYTEST_CURRENT_TEST"}
_TOOLS = (3, 4)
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


class Monitor:
    """One active watch; the audit hook it needs stays installed and idle."""

    active: "Monitor | None" = None
    hooked = False

    def __init__(self, tool: int, root: Path, sites: Sequence[str]) -> None:
        self.tool = tool
        self.prefix = f"{root}{os.sep}"
        self.sites = tuple(sites)
        self.seen = Seen()

    @staticmethod
    def start(root: Path, sites: Sequence[str]) -> "Monitor | None":
        monitoring = sys.monitoring
        tool = next((t for t in _TOOLS if monitoring.get_tool(t) is None), None)
        if tool is None:
            return None
        if not Monitor.hooked:
            sys.addaudithook(_audit)
            Monitor.hooked = True
        monitor = Monitor(tool, root, sites)
        monitoring.use_tool_id(tool, "testtorrent")
        monitoring.register_callback(tool, monitoring.events.PY_START, monitor._started)
        monitoring.set_events(tool, monitoring.events.PY_START)
        monitoring.restart_events()
        Monitor.active = monitor
        return monitor

    def stop(self) -> Seen:
        Monitor.active = None
        monitoring = sys.monitoring
        monitoring.set_events(self.tool, 0)
        monitoring.register_callback(self.tool, monitoring.events.PY_START, None)
        monitoring.free_tool_id(self.tool)
        return self.seen

    def _started(self, code: CodeType, offset: int) -> object:
        if code is _ASK:
            key = sys._getframe(1).f_locals.get("key")
            if isinstance(key, str | bytes) and os.fsdecode(key) not in _OWN:
                self.seen.environment.add(os.fsdecode(key))
            return None
        if code in _LIST:
            self.seen.whole_environment = True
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
