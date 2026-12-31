"""Report an unchanged test file's tests without importing it, and still run them.

A recorded discovery names every test in the file, so each gets a stand-in item
under the same node id. A file is imported only if one of its tests has to run:
the real item then runs in the stand-in's place, in the same session.
"""

import pytest
import re
from collections.abc import Mapping, Sequence


REUSED = "reused by TestTorrent: a recorded pass applies to the current inputs"


class UnimportedItem(pytest.Item):
    def runtest(self):
        raise AssertionError("a stand-in is replaced by its test before it runs")


class MissingItem(pytest.Item):
    def runtest(self):
        pytest.fail(
            f"TestTorrent: {self.nodeid} was recorded for this file, "
            "but importing it no longer yields it",
            pytrace=False,
        )


class UnimportedModule(pytest.Module):
    names: Sequence[str] = ()

    def collect(self):
        for name in self.names:
            yield UnimportedItem.from_parent(self, name=name)


class Unimported:
    def __init__(self, cases: Mapping[str, Sequence[str]]):
        self.cases = cases
        self.imported: dict[str, tuple[pytest.Module, dict[str, pytest.Item]]] = {}

    @pytest.hookimpl(tryfirst=True)
    def pytest_pycollect_makemodule(self, module_path, parent):
        try:
            path = module_path.relative_to(parent.config.rootpath).as_posix()
        except ValueError:
            return None
        if path not in self.cases:
            return None
        module = UnimportedModule.from_parent(parent, path=module_path)
        module.names = [case.partition("::")[2] for case in self.cases[path]]
        return module

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_protocol(self, item, nextitem):
        if not any(isinstance(each, UnimportedItem) for each in (item, nextitem)):
            return None
        # The next item is resolved too, so fixtures shared with it stay set up.
        reals = self._real(item)
        following = [*reals[1:], *self._real(nextitem)[:1], None]
        # xdist accepts a report only for the test at the index it sent, so each
        # real test stands at that index while it runs.
        tests = item.session.items
        position = next((i for i, each in enumerate(tests) if each is item), None)
        for real, after in zip(reals, following):
            if position is not None:
                tests[position] = real
            item.ihook.pytest_runtest_protocol(item=real, nextitem=after)
        if position is not None:
            tests[position] = item
        return True

    def _real(self, item) -> list:
        """The tests an item stands for: itself, one test, or its whole file."""
        if not isinstance(item, UnimportedItem):
            return [] if item is None else [item]
        stand_in = item.parent
        if stand_in.nodeid not in self.imported:
            module = pytest.Module.from_parent(stand_in.parent, path=stand_in.path)
            found = list(item.session.genitems(module))
            item.config.hook.pytest_collection_modifyitems(
                session=item.session, config=item.config, items=found
            )
            self.imported[stand_in.nodeid] = module, {i.nodeid: i for i in found}
        module, items = self.imported[stand_in.nodeid]
        if item.name == stand_in.nodeid and items:
            return list(items.values())
        return [
            items.get(item.nodeid) or MissingItem.from_parent(module, name=item.name)
        ]


FILE_REUSED = "reused by TestTorrent: every test in this file has a recorded pass"


# A file whose source shows a test is stood in for; pytest collects any other.
DEFINES_TESTS = re.compile(
    rb"^[ \t]*(?:(?:async[ \t]+)?def[ \t]+test|class[ \t]+Test)", re.MULTILINE
)


class ReusedItem(pytest.Item):
    def runtest(self):
        raise AssertionError("a reused file is skipped before it runs")

    def reportinfo(self):
        # pytest asserts a line number when it reports a skip mark.
        return self.path, 0, self.name


class ReusedModule(pytest.Module):
    def collect(self):
        name = self.path.relative_to(self.config.rootpath).as_posix()
        yield ReusedItem.from_parent(self, name=name)


class ReusedFiles:
    """An accepted run: every recorded test passed, so none runs and none is read."""

    def __init__(self, discoveries: Sequence[str], stand_ins: Sequence[str]):
        self.discoveries = frozenset(discoveries)
        self.stand_ins = frozenset(stand_ins)
        self.reported: list[str] = []

    def _path(self, config, path):
        try:
            return path.relative_to(config.rootpath).as_posix()
        except ValueError:
            return None

    @pytest.hookimpl(tryfirst=True)
    def pytest_pycollect_makemodule(self, module_path, parent):
        if self._path(parent.config, module_path) not in self.stand_ins:
            return None
        return ReusedModule.from_parent(parent, path=module_path)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        for item in items:
            if self._path(config, item.path) in self.discoveries:
                reason = FILE_REUSED if isinstance(item, ReusedItem) else REUSED
                item.add_marker(pytest.mark.skip(reason=reason))

    def pytest_runtest_logreport(self, report):
        path, _, name = report.nodeid.partition("::")
        if report.skipped and path == name and path in self.stand_ins:
            self.reported.append(path)

    def pytest_terminal_summary(self, terminalreporter, config):
        terminalreporter.write_line(
            "TestTorrent: 0 tests selected to run; everything is reused, "
            f"{len(self.reported)} files not imported"
        )
        if config.option.verbose >= 0:
            for path in sorted(self.reported):
                terminalreporter.write_line(f"  {path}: reused")


UNIMPORTED = "testmon_unimported"


REUSED_FILES = "testmon_reused_files"
