"""The only file pytest loads, and the only one that sees the run's options.

From graph.md, "What the code looks like":

> **One place sees the run's options.** The plugin, which also holds every pytest hook, and what it runs for a person.

From README.md, "Use it":

> `--testtorrent-peers N` replaces `-n N`. Every other pytest option means what it always means.
"""

import os
from collections.abc import Callable, Generator
from pathlib import Path

import pytest

from testtorrent.observe import reads
from testtorrent.observe.scope import Scope, current, open_scope
from testtorrent.questions import discover, imports, split
from testtorrent.run import fixtures, peers
from testtorrent.run.peers import Options
from testtorrent.run.shared import Left, Shared
from testtorrent.run.summary import Counts, before, last_line
from testtorrent.swarm.session import ApiException, HTTPError

EARLIER = "testtorrent_earlier"


class Run:
    """What the hooks of one pytest session remember."""

    def __init__(self) -> None:
        """Start with nothing collected, run or shared."""
        self.collected: dict[str, list[pytest.Item | pytest.Collector]] = {}
        self.reports: list[pytest.TestReport] = []
        self.shared: Shared | None = None
        self.refused: str | None = None
        self.failed: dict[str, str] = {}
        self.outside = Scope()
        self.collect_reads: dict[str, Scope] = {}

    def listing(self, nodeid: str) -> list[pytest.Item] | None:
        """Name every test collected under a node, None when a part of it was not collected."""
        if nodeid not in self.collected:
            return None
        found: list[pytest.Item] = []
        for node in self.collected[nodeid]:
            if isinstance(node, pytest.Item):
                found.append(node)
                continue
            below = self.listing(node.nodeid)
            if below is None:
                return None
            found += below
        return found

    def attempt(self, step: Callable[[Shared], None]) -> None:
        """Do one thing with the server; a refusal loses that answer only, and is said."""
        if self.shared is None:
            return
        try:
            step(self.shared)
        except ApiException as error:
            self.refused = f"{error.status} {error.body or error.reason}"
        except HTTPError as error:
            self.refused = f"unreachable: {type(error).__name__}"


OPTIONS = pytest.StashKey[Options]()
RUN = pytest.StashKey[Run]()


class Seen:
    """What two hooks that pytest passes no config are given, held until the loop reads it."""

    def __init__(self) -> None:
        """Start with nothing seen."""
        self.collected: dict[str, list[pytest.Item | pytest.Collector]] = {}
        self.reports: list[pytest.TestReport] = []


SEEN = Seen()


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add --testtorrent-peers, --testtorrent-again and --testtorrent-why."""
    group = parser.getgroup("testtorrent")
    group.addoption("--testtorrent-peers", type=int, default=1, metavar="N")
    group.addoption("--testtorrent-again", action="store_true")
    group.addoption("--testtorrent-why", metavar="TEST")
    parser.addini("testtorrent_exclude", "paths the root holds by name only", type="linelist")


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    """Start seeing reads before any conftest or project module is imported."""
    if os.environ.get("TESTTORRENT_URL"):
        reads.install(Path(str(early_config.rootpath)))


def pytest_configure(config: pytest.Config) -> None:
    """Read the run's options and environment, once, into plain values."""
    config.stash[OPTIONS] = Options(
        peers=config.getoption("testtorrent_peers"),
        again=config.getoption("testtorrent_again"),
        why=config.getoption("testtorrent_why"),
        url=os.environ.get("TESTTORRENT_URL") or None,
        api_key=os.environ.get("TESTTORRENT_API_KEY") or None,
        keep=os.environ.get("TESTTORRENT_KEEP") or None,
    )
    config.stash[RUN] = Run()
    if config.stash[OPTIONS].url:
        reads.use(split.python, split.config, imports.imported)
        config.stash[RUN].outside = reads.install(Path(str(config.rootpath)))


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(
    collector: pytest.Collector,
) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
    """Keep what collecting a test file read, for its discovery and its calls."""
    if not isinstance(collector, pytest.Module):
        return (yield)
    with open_scope(discover.question(collector.nodeid)) as scope:
        report = yield
    collector.config.stash[RUN].collect_reads[collector.nodeid] = scope
    return report


@pytest.hookimpl(wrapper=True)
def pytest_fixture_setup(
    fixturedef: pytest.FixtureDef[object], request: pytest.FixtureRequest
) -> Generator[None, object, object]:
    """Observe a fixture's set-up."""
    with fixtures.set_up(request.config.stash[RUN].shared, fixturedef, request):
        return (yield)


def pytest_fixture_post_finalizer(fixturedef: pytest.FixtureDef[object], request: pytest.FixtureRequest) -> None:
    """Say that a fixture has been finalised."""
    fixtures.finalized(request.config.stash[RUN].shared, fixturedef, request)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, None, None]:
    """Publish a test's call when it has ended, before its fixtures are cleaned up."""
    run = item.config.stash[RUN]
    scope = current()
    reports = [report for report in SEEN.reports if report.nodeid == item.nodeid]
    if scope is not None:
        observed = [scope, *_observed(run, item.nodeid.partition("::")[0])]
        run.attempt(lambda shared: fixtures.verdict(shared, item, reports, observed))
    return (yield)


def pytest_collectreport(report: pytest.CollectReport) -> None:
    """Remember what pytest collected under each node, before anything is deselected."""
    SEEN.collected[report.nodeid] = list(report.result)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    """Remember how each phase of the test that is running ended."""
    SEEN.reports.append(report)


def pytest_report_teststatus(report: pytest.TestReport) -> tuple[str, str, str] | None:
    """Count a test answered earlier apart from those that ran."""
    if (EARLIER, True) not in report.user_properties:
        return None
    if report.passed:
        return "answered earlier", ".", "ANSWERED EARLIER"
    return "failed (answered earlier)", "F", "FAILED (answered earlier)"


def pytest_runtestloop(session: pytest.Session) -> bool | None:
    """Take the work that is left instead of running every collected test."""
    config = session.config
    options, run = config.stash[OPTIONS], config.stash[RUN]
    run.collected = SEEN.collected
    broken = session.testsfailed and not config.option.continue_on_collection_errors
    if broken or config.option.collectonly or not options.url or not options.api_key:
        return None
    paths = {item.nodeid: item.nodeid.partition("::")[0] for item in session.items}
    files = sorted(set(paths.values()))
    shared = Shared(
        options.url, options.api_key, Path(str(config.rootpath)), config.getini("testtorrent_exclude"), keep=options.keep
    )
    try:
        shared.open(files)
    except HTTPError:
        return None
    except ApiException as error:
        if error.status in (502, 503, 504):
            return None
        run.refused = f"{error.status} {error.body or error.reason}"
    run.shared = shared
    listings = {path: found for path in files if (found := run.listing(path)) is not None}
    read = {path: _observed(run, path) for path in files}
    run.attempt(lambda shared: shared.discovered(listings, read))
    left = Left(0, frozenset(paths), {})

    def ask(shared: Shared) -> None:
        """Keep what the server says is left."""
        nonlocal left
        left = shared.left(session.items)

    run.attempt(ask)
    if options.again:
        left = Left(0, frozenset(paths), {})
    terminal = config.pluginmanager.get_plugin("terminalreporter")
    if terminal is not None:
        terminal.write_line("")
        terminal.write_line(before(left.answered, len(left.to_run), peers.count(options)))
    run.failed = dict(left.failed)
    _run(session, run, left)
    run.attempt(lambda shared: shared.end())
    return True


def _observed(run: Run, path: str) -> list[Scope]:
    """Give what was read outside any question and while the test file was collected."""
    collected = run.collect_reads.get(path)
    return [run.outside, *([collected] if collected else [])]


def _run(session: pytest.Session, run: Run, left: Left) -> None:
    """Run what is left and report the rest as it was answered."""
    options = session.config.stash[OPTIONS]
    for step in peers.schedule(run.shared, options, session.items, left.to_run, left.failed, SEEN.reports):
        if step.execute:
            _execute(run, step.item, step.following)
        else:
            _answered(step.item, step.failure)
        if session.shouldfail:
            raise session.Failed(session.shouldfail)
        if session.shouldstop:
            raise session.Interrupted(session.shouldstop)


def _execute(run: Run, item: pytest.Item, following: pytest.Item | None) -> None:
    """Run one test with its call's scope open, then publish what its phases say."""
    SEEN.reports.clear()
    with open_scope(fixtures.asked(item).call):
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=following)


def _answered(item: pytest.Item, failure: str | None) -> None:
    """Report a test that has an answer without running it."""
    report = pytest.TestReport(
        nodeid=item.nodeid,
        location=item.location,
        keywords=dict.fromkeys(item.keywords, 1),
        outcome="failed" if failure else "passed",
        longrepr=failure,
        when="call",
        user_properties=[(EARLIER, True)],
    )
    item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
    item.ihook.pytest_runtest_logreport(report=report)
    item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Print what ran, what was answered earlier and the last line."""
    run = terminalreporter.config.stash[RUN]
    for name, failure in run.failed.items():
        terminalreporter.section(f"{name} (answered earlier)")
        terminalreporter.write_line(failure)
    if run.refused:
        terminalreporter.write_line(f"testtorrent: the server refused: {run.refused}")
    if run.shared is None:
        counts = Counts(computed=0, bound=0, nodes=0, requests=0, shared=False)
    else:
        counts = run.shared.counts()
    terminalreporter.write_line(last_line(counts))
