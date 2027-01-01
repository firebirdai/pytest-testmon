"""Stock testmon's dependency tracking, and the only place that names testmon.

Every testmon name called here (pytest-testmon 2.4.2):
- testmon.process_code: read_source_sha, Module (.checksums), create_fingerprint
- testmon.testmon_core: TestmonCollector (start_testmon, get_nodes_files_lines, .cov)

Import this only under the watch: it imports pytest and coverage.
"""

import sys
from collections.abc import Collection
from functools import lru_cache
from pathlib import Path

from testmon.process_code import Module, create_fingerprint, read_source_sha
from testmon.testmon_core import TestmonCollector

# The context of what ran for the file as a whole: imports, collection, wider fixtures.
_SHARED = "<shared>"


# One file is parsed once, however many tests and pieces executed it, until it changes.
@lru_cache(maxsize=None)
def _parsed(path: Path, stamp: tuple[int, int, int]) -> Module | None:
    """The file as testmon parses it; None when it gives no block, whatever is wrong with it."""
    try:
        source = read_source_sha(str(path))[0]
        if source is None:
            return None
        module = Module(source_code=source, ext="py")
        return module if module.blocks else None
    except Exception:  # testmon raises on what it cannot decode; the file is then held whole
        return None


def _module(path: Path) -> Module | None:
    if path.suffix != ".py":
        return None
    try:
        state = path.stat()
    except (OSError, ValueError):
        return None
    return _parsed(path, (state.st_mtime_ns, state.st_ctime_ns, state.st_size))


def checksums(path: Path) -> list[int] | None:
    module = _module(path)
    return None if module is None else list(module.checksums)


def executed(path: Path, lines: Collection[int]) -> list[int] | None:
    """The checksums of the blocks that have one of these lines."""
    module = _module(path)
    return None if module is None else list(create_fingerprint(module, lines))


class Tracking:
    """Testmon's per-test line collection over one run. Start it before pytest."""

    def __init__(self, root: Path) -> None:
        self._collector = TestmonCollector(str(root))
        self._name = _SHARED
        self._collector.start_testmon(_SHARED)
        self._tracer = sys.gettrace()
        self.lost = False

    def switch(self, name: str | None) -> str:
        """Attribute what runs next to this test, or to the whole file; returns the one before."""
        before, self._name = self._name, name or _SHARED
        self.check()
        self._collector.start_testmon(self._name)
        return before

    def check(self) -> None:
        """A test that took the trace function away left lines unseen."""
        self.lost = self.lost or sys.gettrace() is not self._tracer

    def finish(self) -> tuple[dict[str, dict[str, set[int]]], dict[str, set[int]]]:
        """Lines by test and file, and the lines of the file as a whole."""
        self.check()
        self._collector.cov.stop()
        tests, _ = self._collector.get_nodes_files_lines(dont_include=None)
        shared = tests.pop(_SHARED, {})
        shared.pop(_SHARED, None)  # testmon's stand-in for a test's own file
        return tests, shared
