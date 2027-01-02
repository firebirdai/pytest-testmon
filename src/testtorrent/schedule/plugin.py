"""The pytest hooks that order, skip, run and publish tests; without a store address none are registered."""

import os
import platform
import random
import uuid
from functools import cached_property
from pathlib import Path

import pytest

from testtorrent.environment import environment
from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict

from testtorrent.selection_testmon import Selection

from .asking import Asking
from .collection import Decision, Recorder, name_of_collection
from .shared import Deps, encode, name_of
from .store import Store
from .whole_file import WholeFile, failed_proofs, name_of_all_passed

STORE, KEY_FILE, JOB = "TESTTORRENT_STORE", "TESTTORRENT_API_KEY_FILE", "TESTTORRENT_JOB"
_BY_PROOF = "by proof"
_HELD = "held elsewhere"
_PROPERTIES: dict[str, tuple[str, str]] = {}  # one tuple per reason, shared by every report
_UNRECORDED = "unrecorded"  # the claim key of a test with no fingerprint yet
# SHORTCUT: one claim length for every test; a longer test may run twice. Upgrade: length from its recorded duration.
_CLAIM_SECONDS = int(os.environ.get("TESTTORRENT_CLAIM_SECONDS", "600"))
WORK_REMAINS = 75  # a pass left tests to the jobs that hold them


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_load_initial_conftests(early_config):
    """Register the controller or the worker hooks, only when a store address is set."""
    address = os.environ.get(STORE)
    if not address:
        return (yield)
    worker = "PYTEST_XDIST_WORKER" in os.environ
    options = early_config.known_args_namespace
    if not worker and (getattr(options, "numprocesses", None) or getattr(options, "dist", "no") != "no"):
        early_config.pluginmanager.register(Controller(address), "testtorrent-controller")
        return (yield)
    if worker:
        # An xdist worker starts `uname` and `file` to describe itself. Both answers are cached,
        # so asking first keeps that start out of the shared window.
        platform.platform()
        platform.processor()
    early_config.pluginmanager.register(Run(early_config, address), "testtorrent-run")
    return (yield)


def _key() -> str:
    try:
        return Path(os.environ[KEY_FILE]).read_text().strip()
    except (KeyError, OSError, ValueError):
        return ""  # the store refuses, and every test runs


def _new_job() -> str:
    return os.environ.get(JOB) or uuid.uuid4().hex


class Report:
    """One reason per test, printed where the terminal is."""

    def __init__(self):
        self.executed = self.by_proof = self.held = 0  # counted, not kept: pytest's reports hold the reasons
        self.unreachable = False
        self.asks = self.publishes = self.fetches = self.bytes = 0
        self.lines: list[str] = []  # one per worker
        self.collection_line: str | None = None  # printed by the process that decided
        self.left_out: frozenset[str] = frozenset()  # test files not collected, by proof
        self.items = 0  # collected

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionstart(self, session):
        """Print the job's name and the seed of its file order before anything else, also under -q."""
        terminal = session.config.pluginmanager.get_plugin("terminalreporter")
        if terminal is not None:  # the seed of the file order is the job's name
            terminal.write_line(f"testtorrent: job={self.job} file-order-seed={self.job}")

    def pytest_runtest_logreport(self, report):
        """Count the reason each test reports."""
        for name, value in report.user_properties:
            if name == "testtorrent" and report.when == "setup":
                self.by_proof += value == _BY_PROOF
                self.held += value == _HELD
                self.executed += value not in (_BY_PROOF, _HELD)

    def pytest_report_teststatus(self, report):
        """Count a test skipped by proof as passed."""
        # Counted with the passed tests, so that the totals equal plain pytest's.
        if report.when == "setup" and report.skipped and ("testtorrent", _BY_PROOF) in report.user_properties:
            return "passed", ".", "PASSED (by proof)"
        return None

    def _decide(self, config, job: str) -> None:
        if config.option.collectonly:
            return
        decision = Decision(config, self.address, _key(), job)
        self.left_out, self.collection_line = decision.decide()
        self._count(decision.store)

    def _count(self, store: Store) -> None:
        """Add one connection's requests and bytes to the job's."""
        self.asks += store.asks
        self.publishes += store.publishes
        self.fetches += store.fetches
        self.bytes += store.bytes

    def _succeed_if_all_proved(self, session) -> None:
        """pytest calls a run without tests a failure; not one whose files were all left out by proof."""
        if session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED and self.left_out and not self.items:
            session.exitstatus = pytest.ExitCode.OK
        if session.exitstatus == pytest.ExitCode.OK and self.held:
            session.exitstatus = WORK_REMAINS

    def pytest_terminal_summary(self, terminalreporter):
        """Print the job's counts and one reason per test."""
        terminalreporter.section("testtorrent")
        if self.unreachable:
            terminalreporter.line("store unreachable: tests without an answer were run")
        terminalreporter.line(
            f"{self.executed} executed, {self.by_proof} by proof, {self.asks} asks, {self.publishes} publishes, "
            f"{self.fetches} records, {self.bytes} bytes, {self.held} held elsewhere"
        )
        for line in [self.collection_line] if self.collection_line else []:
            terminalreporter.line(line)
        for line in self.lines:
            terminalreporter.line(line)
        # Read from the reports pytest already holds.
        for reports in terminalreporter.stats.values():
            for report in reports:
                if getattr(report, "when", None) == "setup":
                    for name, reason in report.user_properties:
                        if name == "testtorrent":
                            terminalreporter.line(f"{report.nodeid}: {reason}")


class Controller(Report):
    """The process that hands out tests under xdist: decides the files once and sums the counts."""
    def __init__(self, address: str):
        super().__init__()
        self.address = address
        self.job = _new_job()
        self.config = None
        self.decided = False

    def pytest_configure(self, config):
        """Turn off the largest-first re-sort under loadfile and loadscope."""
        self.config = config
        # The documented option --no-loadscope-reorder; xdist reads it when it schedules.
        self.reorder_off = getattr(config.option, "dist", "no") in ("loadfile", "loadscope")
        if self.reorder_off:
            config.option.loadscopereorder = False

    def pytest_report_header(self, config):
        """Say when the largest-first re-sort was turned off."""
        if self.reorder_off:
            return "testtorrent: --no-loadscope-reorder set for this job: files keep this job's order"
        return None

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        """Give each worker the job name and the files to leave out."""
        node.workerinput["testtorrent_job"] = self.job
        if not self.decided:  # once per job: every worker must collect the same tests
            self.decided = True
            self._decide(self.config, self.job)
        node.workerinput["testtorrent_left_out"] = sorted(self.left_out)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        """Exit with success when every file was left out by proof."""
        self._succeed_if_all_proved(session)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        """Add up one worker's counts and keep its swarm line."""
        output = getattr(node, "workeroutput", {})
        self.items += output.get("testtorrent_items", 0)
        unreachable, asks, publishes, fetches, size = output.get("testtorrent", (False, 0, 0, 0, 0))
        self.unreachable |= unreachable
        self.asks += asks
        self.publishes += publishes
        self.fetches += fetches
        self.bytes += size
        if "testtorrent_swarm" in output:
            self.lines.append(output["testtorrent_swarm"])


class Run(Asking, Report):
    """One process that executes tests: its own selection and client."""

    def __init__(self, config, address: str):
        Asking.__init__(self)
        Report.__init__(self)
        self.config = config
        self.address = address
        self.root = str(config.rootpath)
        self.recorder = Recorder(config)
        self.whole_file = WholeFile()
        self._proved_now = False
        self._ran = self._elsewhere = self._left = 0  # run here, skipped by proof, held by another job
        self._reason_now: str | None = None  # of the test now starting
        self._started = False
        self._claimed: list[tuple[str, str]] = []  # the keys of the test now running
        self._failed = self._skipped = False

    @cached_property
    def job(self) -> str:
        """The run's one name: the controller's in a worker, else made once."""
        return getattr(self.config, "workerinput", {}).get("testtorrent_job") or _new_job()

    # collection

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection(self, session):
        """Decide which files to leave out, or take the controller's decision."""
        given = getattr(self.config, "workerinput", None)
        if given is None:
            self._decide(self.config, self.job)
        else:
            self.left_out = frozenset(given.get("testtorrent_left_out", ()))

    def pytest_ignore_collect(self, collection_path, config):
        """Leave out a file that the decision proved."""
        if collection_path.is_relative_to(config.rootpath):
            if collection_path.relative_to(config.rootpath).as_posix() in self.left_out:
                return True
        return None  # never False: others decide

    def pytest_itemcollected(self, item):
        """Count and note each collected test."""
        self.items += 1
        self.recorder.item(item)

    def pytest_collectreport(self, report):
        """Note a file that was collected whole or failed to collect."""
        self.recorder.report(report)


    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        """Order whole files by a shuffle seeded with the job name, then open the store."""
        job = self.job
        files: dict[Path, list] = {}
        for item in items:
            files.setdefault(item.path, []).append(item)
        order = sorted(files)
        random.Random(job).shuffle(order)  # each job its own order; a file stays whole
        items[:] = [item for path in order for item in files[path]]
        self.store = Store(self.address, _key(), job)

    def pytest_collection_finish(self, session):
        """Publish collection proofs; each test is asked about only just before it runs."""
        if self.store is None or self.config.option.collectonly:
            return
        self.selection = Selection(self.root, environment(self.root))
        # Every worker collects the same files: the first one publishes them, once per job.
        proofs = self.recorder.proofs(self.selection)
        content = {p.test: p.fingerprint for p in proofs if p.verdict == ProofVerdict("passed")}
        self.whole_file.files = {
            path: (ids, content[name]) for path, ids in self.recorder.ids.items()
            if (name := name_of_collection(path)) in content
        }
        if getattr(self.config, "workerinput", {}).get("workerid", "gw0") == "gw0":
            for number, proof in enumerate(proofs, 1):
                self.store.queue(proof)
                if number % 500 == 0:  # the queue is bounded
                    self.store.flush()
            self.store.flush()
        self.recorder.forget()

    # one test

    def _reason(self, test: str) -> str:
        answer = self.answers.get(test)
        if answer:
            return _BY_PROOF if answer == "passed" else f"answer {answer}"
        if self.fingerprints.get(test) or self.unanswered:
            return "store unreachable"
        if test in self.unreadable:
            return "unreadable record"
        return "changed" if test in self.fetched.bodies else "no record"

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        """Ask about this test just before it runs; skip it on a proof, else observe it."""
        if self.selection is None:
            return
        test = item.nodeid
        self._fetch([test])
        self._ask([test])
        reason = self._reason(test)
        keys = [(test, f) for f in self.fingerprints.get(test) or [_UNRECORDED]]
        if reason != _BY_PROOF and not self.store.claim(keys, _CLAIM_SECONDS):
            reason = _HELD  # another job is running it: leave it, remember nothing
        self._reason_now = reason
        self._proved_now = reason == _BY_PROOF
        if reason == _HELD:
            self._left += 1
            pytest.skip(_HELD)
        self._claimed = [] if reason == _BY_PROOF else keys
        if reason == _BY_PROOF:
            self._elsewhere += 1
            pytest.skip(_BY_PROOF)
        self._ran += 1
        self.selection.start(item)
        self._started = True

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        """Put the reason on the setup report only: pytest keeps it there."""
        report = yield
        if report.when == "setup" and self._reason_now is not None:
            reason, self._reason_now = self._reason_now, None
            report.user_properties.append(_PROPERTIES.setdefault(reason, ("testtorrent", reason)))
        return report

    def pytest_runtest_logreport(self, report):
        """Remember whether the test failed or was skipped."""
        super().pytest_runtest_logreport(report)
        self._failed |= report.failed
        self._skipped |= report.skipped

    def pytest_runtest_logfinish(self, nodeid):
        """Publish the verdict as soon as the test ends, then forget the test."""
        self._publish(nodeid)
        self._forget()
        self._claimed = []

    def _publish(self, nodeid: str) -> None:
        started, self._started = self._started, False
        proved, self._proved_now = self._proved_now, False
        failed, self._failed = self._failed, False
        skipped, self._skipped = self._skipped, False
        if proved:  # every current observation's dependencies, so the union is no narrower than any
            found = [self.fetched.resolve(text) for text in self.fingerprints[nodeid].values()]
            if proof := self._file_proof(nodeid, found):
                self.store.publish(proof)
        if not started:
            return
        if self._claimed:
            self.store.claim(self._claimed, 0)  # done: the store's delete, whatever the verdict
        own, shared = self.selection.finish(nodeid)  # read also after a skip, to clear it
        if skipped and not failed:
            return
        names, parts = "", {}
        if shared:
            part = encode(shared)
            names = name_of(part)
            parts[names] = self.fetched.parts[names] = part
        text = f"{names}\n{encode(own)}"
        if failed:
            self._fail_file(nodeid)
        fingerprint = self.selection.current(own | shared)
        if fingerprint is None:
            return  # an empty or unreadable observation is never a proof
        # A held failure outlives a pass of this run, so such a test never counts for its file's proof.
        good = not failed and self.answers.get(nodeid) != "failed"
        if good and (whole := self._file_proof(nodeid, [own, shared])):
            self.store.queue(whole)  # goes with this test's own publish
        proof = Proof(nodeid, ProofVerdict("failed" if failed else "passed"), fingerprint=fingerprint)
        if text not in self.fetched.bodies.get(nodeid, ()):
            proof.record = text
        self.store.publish(proof, parts)  # at once: the other jobs ask just before they run

    def _fail_file(self, test: str) -> None:
        """One request, on a failure only; the verdicts travel with the test's own publish."""
        path = test.split("::")[0]
        reply = self.store.records([name_of_all_passed(path)], [])
        content = self.selection.collected(self.config.rootpath / path)
        if reply and content:
            for proof in failed_proofs(path, reply.records[0], content, self.selection):
                self.store.queue(proof)

    def _file_proof(self, test: str, observations: list[Deps]) -> Proof | None:
        return self.whole_file.ended(test, observations, self.selection)

    # end

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        """Flush what is waiting and hand this worker's counts over."""
        self._succeed_if_all_proved(session)
        if self.store is None:
            return
        if self.selection is not None:
            self.selection.close()
        self.store.flush(last=True)
        self.unreachable = self.store.unreachable
        self._count(self.store)
        line = (
            f"swarm: unproved={self._ran + self._left} run-here={self._ran} proved-elsewhere={self._elsewhere} "
            f"store={'unreachable' if self.unreachable else 'ok'}"
        )
        self.lines.append(line)
        output = getattr(session.config, "workeroutput", None)
        if output is not None:
            output["testtorrent_items"] = self.items
            output["testtorrent_swarm"] = line
            output["testtorrent"] = (self.unreachable, self.asks, self.publishes, self.fetches, self.bytes)
        self.store = None
