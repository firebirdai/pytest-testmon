"""Every call into pytest: refusals, the run, collecting a file, running a test, showing it."""

import fnmatch
import os
import platform
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from testtorrent import _native, observe, parent, terminal
from testtorrent.parent import Trouble
from testtorrent.settings import OPTION, Settings, Unset, read
from testtorrent.sides import Collected, Phase, Ran
from testtorrent.swarm import Swarm

_SWARM: pytest.StashKey[tuple[Settings, Swarm]] = pytest.StashKey()
_ALONE = ("collectonly", "setuponly", "setupplan", "usepdb")


def add_option(parser: pytest.Parser) -> None:
    help = "find the answers already held and ask only the rest"
    parser.addoption(OPTION, action="store_true", help=help)


def refuse(config: pytest.Config) -> int | None:
    """The exit status of a run that must stop before it starts."""
    if not config.getoption(OPTION):
        return None
    if config.getoption("numprocesses", None):
        print(terminal.another_runner())
        return pytest.ExitCode.USAGE_ERROR
    try:
        read(os.environ, config.rootpath)
    except Unset as unset:
        print(terminal.unset(str(unset)))
        return pytest.ExitCode.USAGE_ERROR
    return None


def begin(config: pytest.Config) -> observe.Start | None:
    """Watch from before the first conftest is imported."""
    if not getattr(config.known_args_namespace, "testtorrent", False):
        return None
    return observe.begin(config.rootpath, _native.consumed)


def takes_over(session: pytest.Session) -> bool:
    """True when the swarm will ask, so pytest collects nothing here."""
    config = session.config
    if not config.getoption(OPTION):
        return False
    side = _Side(session)
    mode = next((m for m in _ALONE if config.getoption(m, False)), None)
    if mode:
        side.say(terminal.not_sharing(mode))
        return False
    settings = read(os.environ, config.rootpath)
    version = platform.python_version()
    environment = f"{platform.system()} {platform.machine()} python {version}"
    swarm = Swarm(
        settings,
        side,
        _native.name,
        _native.consumed,
        _native.Project,
        environment,
        _branch(config.rootpath),
    )
    if not swarm.traceable():
        side.say(terminal.no_file_trace())
        return False
    config.stash[_SWARM] = (settings, swarm)
    session.items = []
    return True


def ask(session: pytest.Session) -> bool | None:
    """The run loop; None leaves pytest's own loop to run as usual."""
    held = session.config.stash.get(_SWARM, None)
    if held is None:
        return None
    status = parent.invoke(*held)
    session.testscollected = 1
    session.testsfailed = int(bool(status))
    return True


def _branch(directory: Path) -> str:
    command = ["git", "-C", str(directory), "branch", "--show-current"]
    named = subprocess.run(command, capture_output=True, text=True, check=False)
    return named.stdout.strip()


class _Reports:
    """The reports of one collection or one test."""

    def __init__(self) -> None:
        self.tests: list[pytest.TestReport] = []
        self.failures: list[str] = []

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self.tests.append(report)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.failed:
            self.failures.append(report.longreprtext)


class _Side:
    """Holds one file's items in its piece holder, and the failures this peer showed."""

    def __init__(self, session: pytest.Session) -> None:
        self._session = session
        self._config = session.config
        self._items: dict[str, pytest.Item] = {}
        self._troubles: list[Trouble] = []

    def say(self, line: str) -> None:
        reporter = self._config.pluginmanager.get_plugin("terminalreporter")
        if reporter is None:
            print(line, flush=True)
        else:
            reporter.write_line(line)

    def troubles(self) -> Sequence[Trouble]:
        return self._troubles

    def test_files(self) -> Sequence[str]:
        """The files pytest's own configuration names as test files."""
        root = self._config.rootpath
        patterns = self._config.getini("python_files")
        skipped = self._config.getini("norecursedirs")
        starts = self._config.getini("testpaths") or ["."]
        # SHORTCUT: collect_ignore in a conftest is not read; such a file is discovered anyway.
        found: set[str] = set()
        for start in starts:
            for directory, names, files in os.walk(root / start):
                names[:] = [
                    n
                    for n in names
                    if not any(fnmatch.fnmatch(n, p) for p in skipped)
                    and not Path(directory, n, "pyvenv.cfg").exists()
                ]
                found.update(
                    Path(directory, f).relative_to(root).as_posix()
                    for f in files
                    if any(fnmatch.fnmatch(f, p) for p in patterns)
                )
        return sorted(found)

    def collect(self, file: str) -> Collected:
        """Runs in a forked piece holder, so what it unregisters is its own."""
        self._mute()
        reports = _Reports()
        self._config.pluginmanager.register(reports)
        try:
            items = self._session.perform_collect([str(self._config.rootpath / file)])
        except pytest.UsageError as error:
            return Collected(failure="\n".join(reports.failures) or str(error))
        finally:
            self._config.pluginmanager.unregister(reports)
        self._items = {item.nodeid: item for item in items}
        failure = "\n".join(reports.failures) or None
        return Collected(tuple(self._items), failure)

    def run(self, test: str) -> Ran:
        reports = _Reports()
        self._config.pluginmanager.register(reports)
        item = self._items[test]
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
        hook = self._config.hook
        phases = tuple(
            Phase(r.when, r.outcome, r.longreprtext or None)
            for r in reports.tests
            if r.when != "collect"
        )
        sent = tuple(
            hook.pytest_report_to_serializable(config=self._config, report=r)
            for r in reports.tests
        )
        return Ran(phases, sent)

    def show(self, ran: Ran) -> None:
        hook = self._config.hook
        for data in ran.reports:
            report = hook.pytest_report_from_serializable(config=self._config, data=data)
            hook.pytest_runtest_logreport(report=report)
            if report.failed:
                self.say(f"FAILED {report.nodeid} ({report.when})\n{report.longreprtext}")
                self._troubles.append(Trouble(report.nodeid, f"{report.when} failed"))

    def _mute(self) -> None:
        manager = self._config.pluginmanager
        if manager.get_plugin("terminalreporter") is not None:
            manager.unregister(name="terminalreporter")
