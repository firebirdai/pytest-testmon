"""Which files one question read for itself, and which only to load or report them. It only watches."""

import linecache
import os
import sys
from collections import Counter
from dataclasses import dataclass, field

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


@dataclass
class Seen:
    """Names of one question; grows with what that question read."""

    # Opens by tools, and files anyone else read through the source cache, by real path.
    tool_opens: Counter[str] = field(default_factory=Counter)
    data: set[str] = field(default_factory=set)


class Monitor:
    """One active watch; the audit hook it needs stays installed and idle."""

    active: "Monitor | None" = None
    hooked = False

    def __init__(self) -> None:
        self.seen = Seen()
        self._getlines = linecache.getlines

    @staticmethod
    def start() -> "Monitor":
        if not Monitor.hooked:
            sys.addaudithook(_audit)
            Monitor.hooked = True
        monitor = Monitor()

        def lines(filename: str, module_globals: "dict[str, object] | None" = None) -> list[str]:
            # A source already cached is read with no open.
            if not _by_a_tool():
                monitor.seen.data.add(os.path.abspath(filename))
            return monitor._getlines(filename, module_globals)

        linecache.clearcache()
        linecache.getlines = lines
        Monitor.active = monitor
        return monitor

    def stop(self) -> Seen:
        Monitor.active = None
        linecache.getlines = self._getlines
        return self.seen


def _audit(event: str, arguments: tuple[object, ...]) -> None:
    monitor = Monitor.active
    if monitor is not None and event == "open" and isinstance(arguments[0], str | bytes | os.PathLike):
        if _by_a_tool():
            # Not `realpath`: a system call for each part of each name, and the trace names what was asked for.
            monitor.seen.tool_opens[os.path.abspath(os.fsdecode(arguments[0]))] += 1


def _by_a_tool() -> bool:
    """Whether the nearest frame that reads for itself is the importer's or a tool's."""
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_code.co_filename
        if not any(helper in name for helper in _HELPERS):
            return any(tool in name for tool in _TOOLS)
        frame = frame.f_back
    return False
