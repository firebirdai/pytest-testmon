"""The seam: pytest-testmon 2.4.3b4 selects. This is the only module that imports testmon."""

import hashlib
import json

from testmon.imports import NameGraph
from testmon.process_code import match_fingerprint
from testmon.testmon_core import TestmonCollector, TestmonData, own_line

_MODEL = "testtorrent-testmon-2.4.3b4-v2"
# testmon memoizes what each block reads, test functions included; a new graph every so often bounds that.
_NAME_MEMO_TESTS = 100
_Deps = dict[str, list[int]]  # root-relative file -> checksums of the blocks depended on


class Selection:
    """testmon's collector for the observation, testmon's match for whether it is current."""

    def __init__(self, root: str, environment: str):
        self._root = root
        # Non-Python files are not part of a fingerprint: testmon does not track them (a documented limit).
        self._environment = [_MODEL, environment]
        # A database object that is never called: no .testmondata is read or written.
        self._data = TestmonData(root, database=object())
        self._data.stable_test_names = set()
        self._data.unlisted_files, self._data.checked_files = set(), {}
        self._collector = TestmonCollector(root, source_tree=self._data.source_tree)
        self._finished = 0

    def start(self, item) -> None:
        """Start observing what this test runs."""
        self._collector.start_testmon(item.nodeid, None, own_line(item, self._root))
        cov = self._collector.cov
        # Named deviation: testmon calls Coverage.erase() after every test, and coverage then builds a new
        # collector that its method cache never frees. Emptying the data alone keeps one collector.
        cov.erase = lambda: cov.get_data().erase()

    def finish(self, test: str) -> tuple[_Deps, _Deps]:
        """(files the test executed, files it only depends on), as testmon would store them."""
        collector = self._collector
        lines = collector.get_batch_coverage_data()
        lines = {test: lines[test]} if test in lines else {}
        executions, sets = self._data.get_tests_fingerprints(
            lines, {}, collector.nodes_imports(lines), collector.module_index(lines)
        )
        self._finished += 1
        if self._finished % _NAME_MEMO_TESTS == 0:
            self._data.names = NameGraph(self._data.source_tree)
        found = executions.get(test, {})
        shared = sets.get(found.get("dependency_set"), [])
        return _by_file(found.get("deps", [])), _by_file(shared)

    def current(self, deps: _Deps) -> str | None:
        """The fingerprint of an observation, or None unless testmon finds all of it in today's files."""
        if not deps:
            return None
        for path, checksums in deps.items():
            module = self._data.source_tree.get_file(path)
            if module is None or not match_fingerprint(module, checksums):
                return None
        value = [*self._environment, sorted((p, sorted(c)) for p, c in deps.items())]
        return hashlib.sha256(json.dumps(value).encode()).hexdigest()

    def collected(self, path) -> str | None:
        """The fingerprint of collecting one test file: its whole content and what every fingerprint has."""
        try:
            with open(path, "rb") as file:
                content = hashlib.sha256(file.read()).hexdigest()
        except OSError:
            return None
        return hashlib.sha256(json.dumps([*self._environment, "collected", content]).encode()).hexdigest()

    def whole(self, deps: _Deps, content: str) -> str | None:
        """The fingerprint of a whole file: its content as collected and what its tests depend on elsewhere."""
        now = self.current(deps) if deps else ""
        if now is None:
            return None
        return hashlib.sha256(json.dumps([*self._environment, "whole", content, now]).encode()).hexdigest()

    def close(self) -> None:
        """Release the engine's collector."""
        self._collector.close()


def _by_file(records: list[dict]) -> _Deps:
    return {record["filename"]: sorted(record["method_checksums"]) for record in records}
