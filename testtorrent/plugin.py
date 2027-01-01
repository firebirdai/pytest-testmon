"""The pytest entry: composes the features; each hook hands over to one of them."""

import os
import platform
import sys
from time import monotonic

import pytest

from testtorrent.features.discover import closure_of, declare, declare_test
from testtorrent.features.peers import BATCH, Board, run_peers, test_files
from testtorrent.features.publish import Publisher, answer
from testtorrent.features.record import dependencies
from testtorrent.features.xdist import scheduler
from testtorrent.lib.fingerprint import Checkout, Recorder
from testtorrent.lib.graph import group
from testtorrent.lib.wire import Run, View

# As the job started the process, before a conftest sets anything.
STARTED = dict(os.environ)
# How a launcher hands its pinned input to the peers it starts.
PINNED = "TESTTORRENT_INPUT"


def pytest_addoption(parser):
    options = parser.getgroup("testtorrent")
    options.addoption("--testtorrent", action="store_true", help="share test results")
    options.addoption("--testtorrent-peers", type=int, default=0, metavar="N")
    options.addoption("--testtorrent-batch", type=int, default=20, metavar="FILES")
    parser.addini("testtorrent_url", "the TestTorrent server")
    parser.addini(
        "testtorrent_deadline", "seconds before giving up on it", default="30"
    )


class Session:
    """One process's run: what it has declared and what the server says of it."""

    def __init__(self, config, warn):
        self.config = config
        self.root = config.rootpath.resolve()
        self.checkout = Checkout(self.root, STARTED)
        self.url = os.environ.get("TESTTORRENT_URL") or config.getini("testtorrent_url")
        run = Run(
            self.url,
            os.environ.get("TESTTORRENT_API_KEY", ""),
            float(config.getini("testtorrent_deadline")),
        )
        self.publisher = Publisher(run, warn)
        self.view = None

    def name(self, path) -> str:
        path = str(path).partition("::")[0]  # ``file::test`` names its file
        path = (self.config.invocation_params.dir / path).resolve()
        return path.relative_to(self.root).as_posix()

    def open(self) -> None:
        if not self.url:
            self.publisher.shared = False
            self.publisher.warn(
                "TestTorrent: results were not shared (set TESTTORRENT_URL)"
            )
            return
        files = map(self.name, test_files(self.config))
        tops = {file: declare(file) for file in files}
        nodes: dict = {}
        root = os.environ.get(PINNED) or self.checkout.input(nodes).id
        goals = group("goals", {f: n.id for f, n in tops.items()}, nodes)
        nodes |= {node.id: node for node in tops.values()}
        environment = f"{sys.platform}-{platform.machine()}-{platform.python_version()}"
        server = self.publisher.server

        def send():
            server.open(root, goals.id, environment, nodes)
            view = View(server, root, tops, declare_test)
            view.refresh()
            return view

        self.view = self.publisher.guard(send)

    def refresh(self) -> None:
        if self.view is not None:
            self.publisher.guard(self.view.refresh)

    def complete(self, failed: bool) -> None:
        if self.view is None:
            return
        self.refresh()
        server, outcome = self.publisher.server, "fail" if failed else "pass"
        # Refused while work another process owns is still open: not a problem.
        warn, self.publisher.warn = self.publisher.warn, lambda _: None
        self.publisher.guard(server.close, outcome)
        self.publisher.warn = warn


class Plugin(Session):
    """A process that collects and runs tests."""

    def __init__(self, config, warn, recorder):
        super().__init__(config, warn)
        self.recorder = recorder
        self.worker = hasattr(config, "workerinput")
        self.collected: dict[str, set[str]] = {}
        self.closures: dict = {}
        self.fixtures: dict = {}
        self.failed: set[str] = set()
        self.answered = 0

    def pytest_sessionstart(self, session):
        self.open()
        if self.view is not None:
            self.view.listen()

    def pytest_ignore_collect(self, collection_path):
        # Every xdist worker has to collect the same tests.
        if self.worker or self.view is None or not collection_path.is_file():
            return None
        if self.name(collection_path) in self.view.answered():
            self.answered += 1
            return True
        return None

    @pytest.hookimpl(hookwrapper=True)
    def pytest_make_collect_report(self, collector):
        if not isinstance(collector, pytest.Module):
            yield
            return
        with self.recorder.reading() as reads:
            yield
        self.collected[self.name(collector.path)] = reads

    def closure(self, file: str, nodes: dict):
        """What importing a test file read, its own source left to the question."""
        if file not in self.closures:
            reads = set(self.collected.get(file, ())) | {f"module:{file}"}
            folders = file.split("/")[:-1]
            for depth in range(len(folders) + 1):
                conftest = "/".join([*folders[:depth], "conftest.py"])
                if (self.root / conftest).is_file():
                    reads.add(f"module:{conftest}")
            slots = self.recorder.expand(reads) - {f"code:{file}"}
            below: dict = {}
            self.closures[file] = closure_of(self.checkout, slots, below), below
        closure, below = self.closures[file]
        nodes |= below
        return closure

    def discovered(self, file: str, items: list, start) -> None:
        nodes: dict = {}
        tests = {item.nodeid: declare_test(file, item.nodeid) for item in items}
        nodes |= {node.id: node for node in tests.values()}
        goals = group("goals", {k: n.id for k, n in tests.items()}, nodes)
        listed = answer("goals", "question-group", goals.id, [("value", goals.id)])
        closure = self.closure(file, nodes)
        reads = dependencies(self.checkout, {f"code:{file}"}, closure, nodes)
        top = self.view.tops[file]
        self.publisher.finish(top, start, reads, {"goals": listed}, "pass", nodes)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_collection_modifyitems(self, config, items):
        collected = list(items)  # before this run's own filters
        yield
        if self.view is None:
            return
        # ``file::test`` collects part of a file, which answers no discovery.
        partial = {self.name(a.split("::")[0]) for a in config.args if "::" in a}
        files: dict[str, list] = {}
        for item in collected:
            files.setdefault(self.name(item.path), []).append(item)
        unlisted = [
            f
            for f in files
            if f in self.view.tops and f not in self.view.listed and f not in partial
        ]
        starts = self.publisher.start([self.view.tops[f] for f in unlisted])
        for file in unlisted:
            top = self.view.tops[file]
            self.discovered(file, files[file], starts.get(top.id))
        self.refresh()
        if self.worker:
            return
        answered = [item for item in items if self.is_answered(item)]
        if answered:
            self.answered += len(answered)
            items[:] = [item for item in items if item not in answered]
            config.hook.pytest_deselected(items=answered)

    def is_answered(self, item) -> bool:
        return self.view.satisfied(declare_test(self.name(item.path), item.nodeid))

    @pytest.hookimpl(hookwrapper=True)
    def pytest_fixture_setup(self, fixturedef):
        # A wider fixture is set up once, so later tests take its reads from here.
        if fixturedef.scope == "function":
            yield
            return
        with self.recorder.reading(later=True) as reads:
            yield
        self.fixtures[fixturedef.argname] = reads

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.failed.add(report.nodeid)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item):
        if self.view is None or not self.publisher.shared:
            yield
            return
        file = self.name(item.path)
        declared = declare_test(file, item.nodeid)
        if declared.id not in self.view.fragments:
            yield
            return
        answered = self.view.satisfied(declared)  # what the feed has said
        start = None if answered else self.publisher.start([declared]).get(declared.id)
        # A start says "already answered" of a failure too: the plan says which.
        late = start and start["disposition"] == "already answered"
        if late:
            self.refresh()
        if answered or late and self.view.satisfied(declared):
            self.answered += 1
            item.add_marker(pytest.mark.skip(reason="TestTorrent: already answered"))
            yield
            return
        with self.recorder.reading() as reads:
            yield
        for name in item.fixturenames:
            reads |= self.fixtures.get(name, set())
        nodes = {declared.id: declared}
        closure = self.closure(file, nodes)
        slots = self.recorder.expand(reads) | {f"code:{file}"}
        direct = slots - dict(closure.edges).keys()
        pinned = dependencies(self.checkout, direct, closure, nodes)
        outcome = "fail" if item.nodeid in self.failed else "pass"
        result = answer("result", "test-result", [item.nodeid, outcome])
        self.publisher.finish(
            declared, start, pinned, {"result": result}, outcome, nodes
        )

    def pytest_sessionfinish(self, session, exitstatus):
        self.complete(bool(self.failed))
        if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and self.answered:
            session.exitstatus = pytest.ExitCode.OK

    def pytest_terminal_summary(self, terminalreporter):
        if self.answered:
            terminalreporter.write_line(
                f"TestTorrent: {self.answered} files or tests already answered"
            )


class Controller(Session):
    """The xdist controller: it sends workers only what is still open."""

    def __init__(self, config, warn):
        super().__init__(config, warn)
        self.read = 0.0

    def pytest_sessionstart(self, session):
        self.open()

    def answered_tests(self) -> set[str]:
        if self.view is None:
            return set()
        if monotonic() - self.read > 1:
            self.read = monotonic()
            self.refresh()
        return {
            test
            for children in self.view.listed.values()
            for test, node in children.items()
            if self.view.satisfied(node)
        }

    def pytest_xdist_make_scheduler(self, config, log):
        return scheduler(config, log, self.answered_tests)

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session, exitstatus):
        self.complete(exitstatus == pytest.ExitCode.TESTS_FAILED)
        if exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and self.answered_tests():
            session.exitstatus = pytest.ExitCode.OK


def warning(config):
    def warn(message):
        reporter = config.pluginmanager.get_plugin("terminalreporter")
        if reporter:
            reporter.write_line(message)
        else:
            print(message)

    return warn


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config):
    args = early_config.known_args_namespace
    alone = not args.testtorrent_peers and not getattr(args, "numprocesses", None)
    if args.testtorrent and alone:
        recorder = Recorder(early_config.rootpath)
        recorder.install()
        early_config._testtorrent_recorder = recorder


@pytest.hookimpl(tryfirst=True)
def pytest_cmdline_main(config):
    if not config.option.testtorrent_peers:
        return None
    session = Session(config, print)
    session.open()
    board = session.view and Board(session.view, session.name)
    if session.view:
        # What this process's conftests set is theirs to set again in a peer.
        os.environ.clear()
        os.environ.update(STARTED)
        os.environ[PINNED] = session.view.root
    try:
        return run_peers(config, board)
    finally:
        if board:
            session.publisher.guard(board.close)


def pytest_ignore_collect(collection_path, config):
    batch = getattr(config, "_testtorrent_batch", None)
    if batch is not None and collection_path.is_file():
        return str(collection_path.resolve()) not in batch or None
    return None


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    # Taken out of the environment: a pytest run by a test is not this peer.
    if (batch := os.environ.pop(BATCH, None)) is not None:
        config._testtorrent_batch = set(batch.split(os.pathsep))
    if not config.option.testtorrent or config.option.testtorrent_peers:
        return
    if getattr(config.option, "numprocesses", None):
        session = Controller(config, warning(config))
    else:
        recorder = getattr(config, "_testtorrent_recorder", None)
        if recorder is None:
            recorder = Recorder(config.rootpath)
            recorder.install()
        session = Plugin(config, warning(config), recorder)
    config.pluginmanager.register(session, "testtorrent-session")
