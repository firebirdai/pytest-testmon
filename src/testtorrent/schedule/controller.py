"""The job: what is left out, the files in flight, the counts and the exit code.

It learns of tests from their reports only. In a run without workers it also hears pytest's own collection.
"""

from pathlib import Path

import pytest

from testtorrent.environment import environment
from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.selection_testmon import Selection

from .decision import Decision, collection_proof, name_of_collection
from .file_proof import file_proof
from .settings import Settings
from .records import fetch, fingerprint_in, resolve
from .store import Store
from .worker import BY_PROOF, FINGERPRINT, HELD, REASON

WORK_REMAINS = 75  # a pass left tests to the jobs that hold them


def read_key(key_file: str) -> str:
    try:
        return Path(key_file).read_text().strip()
    except (OSError, ValueError):
        return ""  # the store refuses, and every test runs


class Recorder:
    """What one process collected, file by file, before any deselection; forgotten once told."""

    def __init__(self, config):
        self.config = config
        self.ids: dict[str, list[str]] = {}
        self.whole: set[str] = set()
        self.broken: set[str] = set()

    def forget(self) -> None:
        self.ids.clear()
        self.whole.clear()
        self.broken.clear()

    def item(self, item) -> None:
        self.ids.setdefault(item.nodeid.split("::")[0], []).append(item.nodeid)

    def report(self, report) -> None:
        """Note whether a file was collected whole or failed."""
        path = report.nodeid.split("::")[0]
        if not path.endswith(".py"):
            return
        if report.failed:
            self.broken.add(path)
        elif report.passed and report.nodeid == path:
            self.whole.add(path)

    def partial(self, path: str) -> bool:
        """--lf and a test named on the command line collect a part of a file."""
        if self.config.getoption("lf", False):
            return True
        given = self.config.invocation_params.dir
        return self.config.rootpath / path in [Path(given, a.split("::")[0]) for a in self.config.args if "::" in a]

    def proofs(self, selection: Selection) -> list[Proof]:
        """The collection proofs for the files seen whole."""
        found = []
        for path in sorted(self.whole | self.broken):
            content = selection.collected(self.config.rootpath / path)
            if content is None or self.partial(path):
                continue
            if path in self.broken:
                found.append(Proof(name_of_collection(path), content, ProofVerdict("failed")))
            elif ids := self.ids.get(path):  # a file without tests is never left out
                found.append(collection_proof(path, content, ids))
        return found


class InFlight:
    """A file with a test not yet ended well."""

    __slots__ = ("ids", "content", "well")

    def __init__(self):
        self.ids: list[str] = []  # known once the file's collection is told
        self.content = ""
        self.well: dict[str, str] | None = {}  # per test ended well, its fingerprint; None: this file gets no proof


class Tally:
    """The counts of one process that ran tests."""

    __slots__ = ("ran", "proved", "held", "unreachable")

    def __init__(self):
        self.ran = self.proved = self.held = 0
        self.unreachable = False


class Controller:
    """One per job."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.job = settings["job"]
        self.config = None
        self.store = Store(settings["address"], read_key(settings["key_file"]), self.job, "controller")
        self.left_out: frozenset[str] = frozenset()  # test files not collected, by proof
        self.collection_line: str | None = None
        self.decided = self.reorder_off = False
        self.items = 0  # collected
        self.files: dict[str, InFlight] = {}
        self.tallies: dict[str, Tally] = {}
        self._selection: Selection | None = None
        self._broken: set[str] = set()

    @property
    def selection(self) -> Selection:
        if self._selection is None:
            root = str(self.config.rootpath)
            self._selection = Selection(root, environment(root))
        return self._selection

    def pytest_configure(self, config):
        """Turn off the largest-first re-sort under loadfile and loadscope."""
        self.config = config
        # The documented option --no-loadscope-reorder; xdist reads it when it schedules.
        self.reorder_off = getattr(config.option, "dist", "no") in ("loadfile", "loadscope")
        if self.reorder_off:
            config.option.loadscopereorder = False

    def pytest_report_header(self, config):
        if self.reorder_off:
            return "testtorrent: --no-loadscope-reorder set for this job: files keep this job's order"
        return None

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self, session):
        """Print the job's name and the seed of its file order before anything else, also under -q."""
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:  # the seed of the file order is the job's name
            terminal.write_line(f"testtorrent: job={self.job} file-order-seed={self.job}")

    # collection

    def decide(self) -> None:
        """Once per job: every worker must collect the same tests."""
        if self.decided or self.config.option.collectonly:
            return
        self.decided = True
        self.left_out, self.collection_line = Decision(self.config, self.store).decide()

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        """Give each worker the job name and the files to leave out."""
        self.decide()
        node.workerinput["testtorrent_settings"] = dict(self.settings)
        node.workerinput["testtorrent_left_out"] = sorted(self.left_out)
        self.tallies[node.gateway.id] = Tally()

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        self.items += len(ids)

    def pytest_collectreport(self, report):
        """A file a worker failed to collect: the runner forwards these reports and no passed ones."""
        path = report.nodeid.split("::")[0]
        if not report.failed or not path.endswith(".py") or path in self._broken or not self.decided:
            return
        if self.config.pluginmanager.get_plugin("testtorrent-run") is not None:
            return  # without workers, the recorder tells it at the end of collection
        self._broken.add(path)
        content = self.selection.collected(self.config.rootpath / path)
        if content is not None and not Recorder(self.config).partial(path):
            self.store.publish([Proof(name_of_collection(path), content, ProofVerdict("failed"))])

    def collected(self, proofs: list[Proof], ids: dict[str, list[str]]) -> None:
        """The collection of a run without workers."""
        self.store.publish(proofs)
        for path, found in ids.items():
            for proof in proofs:
                if proof.test == name_of_collection(path) and proof.verdict == ProofVerdict("passed"):
                    self._expect(path, found, proof.fingerprint)

    def _expect(self, path: str, ids: list[str], content: str) -> None:
        entry = self.files.setdefault(path, InFlight())
        entry.ids, entry.content = ids, content

    # reports

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logreport(self, report):
        path = report.nodeid.split("::")[0]
        header = getattr(report, "testtorrent_file", None)
        if header is not None:
            del report.testtorrent_file  # pytest keeps the report: not the file's ids with it
            content, ids = header
            self.store.publish([collection_proof(path, content, ids)])
            self._expect(path, ids, content)
        node = getattr(report, "node", None)
        tally = self.tallies.setdefault(node.gateway.id if node else "main", Tally())
        tally.unreachable |= getattr(report, "testtorrent_unreachable", False)
        properties = dict(report.user_properties)
        if report.when == "setup" and (reason := properties.get(REASON)):
            tally.proved += reason == BY_PROOF
            tally.held += reason == HELD
            tally.ran += reason not in (BY_PROOF, HELD)
        if report.when == "teardown" and REASON in properties:
            self._ended(path, report.nodeid, None if report.failed else properties.get(FINGERPRINT))
        elif header is not None:
            self._complete(path)  # its other tests may all have ended before it

    def _ended(self, path: str, test: str, fingerprint: str | None) -> None:
        entry = self.files.setdefault(path, InFlight())
        if entry.well is None:
            return
        if fingerprint is None:
            entry.ids, entry.well = [], None
            return
        entry.well[test] = fingerprint
        self._complete(path)

    def _complete(self, path: str) -> None:
        """Publish the file's proof once every test of it ended well, and forget the file."""
        entry = self.files.get(path)
        if entry is None or not entry.ids or entry.well is None or len(entry.well) < len(entry.ids):
            return
        if any(test not in entry.well for test in entry.ids):
            return
        del self.files[path]
        fetched = fetch(self.store, entry.ids)
        observations = []
        for test in entry.ids:
            bodies = fetched.records.get(test, [])
            text = next((b for b in bodies if fingerprint_in(b) == entry.well[test]), None)
            deps = None if text is None else resolve(text, fetched.groups)
            if deps is None:
                return  # a record is missing: the next job collects the file
            observations.append(deps)
        if proof := file_proof(path, entry.ids, observations, entry.content, self.selection):
            self.store.publish([proof])

    def pytest_report_teststatus(self, report):
        """Count a test skipped by proof as passed, so that the totals equal plain pytest's."""
        if report.when == "setup" and report.skipped and (REASON, BY_PROOF) in report.user_properties:
            return "passed", ".", "PASSED (by proof)"
        return None

    # end

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        """pytest calls a run without tests a failure; not one whose files were all left out by proof."""
        if session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and self.left_out and not self.items:
            session.exitstatus = pytest.ExitCode.OK
        if session.exitstatus == pytest.ExitCode.OK and any(t.held for t in self.tallies.values()):
            session.exitstatus = WORK_REMAINS
        if self._selection is not None:
            self._selection.close()

    def pytest_terminal_summary(self, terminalreporter):
        """Print the job's counts and one reason per test."""
        tallies = list(self.tallies.values())
        terminalreporter.section("testtorrent")
        if self.store.unreachable or any(t.unreachable for t in tallies):
            terminalreporter.line("store unreachable: tests without an answer were run")
        terminalreporter.line(
            f"{sum(t.ran for t in tallies)} executed, {sum(t.proved for t in tallies)} by proof, "
            f"{sum(t.held for t in tallies)} held elsewhere"
        )
        if self.collection_line:
            terminalreporter.line(self.collection_line)
        if not self.config.option.collectonly:
            for t in tallies:
                terminalreporter.line(
                    f"swarm: unproved={t.ran + t.held} run-here={t.ran} proved-elsewhere={t.proved} "
                    f"store={'unreachable' if t.unreachable else 'ok'}"
                )
        # Read from the reports pytest already holds.
        for reports in terminalreporter.stats.values():
            for report in reports:
                if getattr(report, "when", None) == "setup":
                    for name, reason in report.user_properties:
                        if name == REASON:
                            terminalreporter.line(f"{report.nodeid}: {reason}")
