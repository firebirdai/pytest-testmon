"""Reuse completed observations during ordinary xdist dispatch."""

import json
import logging
import sqlite3
import zlib
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator
from itertools import islice
from pathlib import Path
from threading import Condition, Thread
from time import monotonic
from typing import TypedDict

import pytest

from testmon.common import DepsNOutcomes
from testmon.file_inputs import input_identity, is_explicit_input
from testmon.process_code import read_source_sha
from testmon.runtime_inputs import test_requires_execution
from testmon.testmon_core import TEST_BATCH_SIZE
from testmon.v2_session import SessionError, V2Session, result_batches

LOG = logging.getLogger(__name__)
LOOKUP_SIZE = 128
LOOKUP_INTERVAL = 0.5
LOOKUP_TIMEOUT = 3
PEER_HINT_TTL = 5


class InputRow(TypedDict):
    test_name: str
    fingerprint: str
    verdict: str
    path: str
    contents: str


def matching_results(
    response: object, nodeids: list[str], root: Path, identities: dict[str, str | None]
) -> set[str]:
    """Match all recorded edges. A matching failure wins over any pass."""
    if not isinstance(response, list):
        raise SessionError("Invalid Testmon live input response")
    requested = set(nodeids)
    graphs: dict[tuple[str, str, str], list[InputRow]] = {}
    for row in response:
        if not isinstance(row, dict) or any(
            not isinstance(row.get(field), str) for field in InputRow.__annotations__
        ):
            raise SessionError("Invalid Testmon live input row")
        name, fingerprint, verdict = (
            row["test_name"],
            row["fingerprint"],
            row["verdict"],
        )
        if (
            name not in requested
            or verdict not in {"passed", "failed"}
            or not fingerprint
        ):
            raise SessionError("Unexpected Testmon live result")
        graphs.setdefault((name, fingerprint, verdict), []).append(row)

    def matches(edge: InputRow) -> bool:
        name = edge["path"]
        if not edge["contents"] or not name:
            return False
        if name not in identities:
            if is_explicit_input(name):
                identities[name] = input_identity(root, name)
            else:
                relative = Path(name)
                path = root / relative
                try:
                    identities[name] = (
                        read_source_sha(path)[1]
                        if not relative.is_absolute()
                        and ".." not in relative.parts
                        and path.resolve().is_relative_to(root)
                        else None
                    )
                except (OSError, RuntimeError, ValueError):
                    identities[name] = None
        return identities[name] == edge["contents"]

    matching: dict[str, set[str]] = {}
    for (name, _, verdict), inputs in graphs.items():
        if any(edge["path"] == name.partition("::")[0] for edge in inputs) and all(
            matches(edge) for edge in inputs
        ):
            matching.setdefault(name, set()).add(verdict)
    return {name for name, verdicts in matching.items() if verdicts == {"passed"}}


class LiveResults:
    def __init__(
        self,
        session: V2Session,
        execution: int,
        root: Path,
        reuse_veto: Callable[[str], bool],
    ):
        self.controller = session
        self.session = session.separate_connection(LOOKUP_TIMEOUT)
        self.execution = execution
        self.root = root.resolve()
        self.reuse_veto = reuse_veto
        self.pending: list[str] = []
        self.active: tuple[str, ...] = ()
        self.candidates: tuple[str, ...] = ()
        self.peer_scopes: frozenset[str] = frozenset()
        self.work_valid_until = 0.0
        self.available: set[str] = set()
        self.used: set[str] = set()
        self.started = False
        self.closed = False
        self.changed = Condition()
        self.reader = Thread(
            target=self.follow, name="testmon-live-results", daemon=True
        )

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_make_scheduler(self, config, log):
        from testmon.proof_scheduler import LiveLoadFileScheduling

        return LiveLoadFileScheduling(config, log, self)

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        node.workerinput["testmon_live_results"] = True

    def eligible(self, nodeid: str) -> bool:
        return not self.reuse_veto(nodeid) and not test_requires_execution(
            self.root, nodeid.partition("::")[0]
        )

    def watch(
        self,
        nodeids: list[str],
        *,
        active: Iterable[str] = (),
        candidates: Iterable[str] = (),
    ) -> None:
        active_batch = tuple(islice(active, LOOKUP_SIZE))
        candidate_batch = tuple(islice(candidates, LOOKUP_SIZE))
        with self.changed:
            if (self.pending, self.active, self.candidates) == (
                nodeids,
                active_batch,
                candidate_batch,
            ):
                return
            self.pending = nodeids
            self.active = active_batch
            self.candidates = candidate_batch
            self.changed.notify()
            if (nodeids or active_batch or candidate_batch) and not self.started:
                self.started = True
                self.reader.start()

    def busy_scopes(self) -> frozenset[str]:
        with self.changed:
            if monotonic() >= self.work_valid_until:
                return frozenset()
            return self.peer_scopes

    def report_work(self, active: tuple[str, ...], candidates: tuple[str, ...]) -> None:
        try:
            reply = self.session.live_work(self.execution, active, candidates)
        except SessionError:
            reply = None
        requested = set(candidates)
        busy = (
            frozenset(
                name.partition("::")[0]
                for name in reply
                if isinstance(name, str) and name in requested
            )
            if isinstance(reply, list)
            else frozenset()
        )
        with self.changed:
            self.peer_scopes = busy
            self.work_valid_until = monotonic() + PEER_HINT_TTL

    def reuse(self, nodeid: str) -> bool:
        with self.changed:
            if nodeid not in self.available:
                return False
            self.used.add(nodeid)
            return True

    def read(self, names: list[str], identities: dict[str, str | None]) -> set[str]:
        response = self.session.live_test_inputs(self.execution, names)
        return matching_results(response, names, self.root, identities)

    def follow(self) -> None:
        identities: dict[str, str | None] = {}
        delay = LOOKUP_INTERVAL
        reported_active = False
        while True:
            with self.changed:
                self.changed.wait_for(
                    lambda: (
                        self.closed
                        or self.pending
                        or self.active
                        or self.candidates
                        or reported_active
                    )
                )
                if self.closed:
                    return
                pending = self.pending
                active = self.active
                candidates = self.candidates
            names = [name for name in pending if self.eligible(name)]
            try:
                available = self.read(names, identities) if names else set()
            except SessionError as error:
                if delay == LOOKUP_INTERVAL:
                    LOG.warning("Testmon live results unavailable: %s", error)
                delay = min(2 * delay, 5)
                available = set()
            else:
                delay = LOOKUP_INTERVAL
            with self.changed:
                self.available = available.intersection(self.pending)
                if self.closed:
                    return
            if active or candidates or reported_active:
                self.report_work(active, candidates)
            reported_active = bool(active)
            with self.changed:
                self.changed.wait_for(lambda: self.closed, delay)

    def close(self) -> None:
        if self.closed:
            return
        with self.changed:
            self.closed = True
            self.changed.notify()
        if self.started:
            self.reader.join()
        self.session.close()

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session):
        self.close()
        valid = set()
        try:
            if not self.used:
                return
            names = iter(sorted(self.used))
            identities: dict[str, str | None] = {}
            if session.exitstatus == pytest.ExitCode.OK:
                while batch := list(islice(names, LOOKUP_SIZE)):
                    response = self.controller.live_test_inputs(self.execution, batch)
                    valid.update(
                        matching_results(response, batch, self.root, identities)
                    )
                if invalidated := self.used.difference(valid):
                    LOG.error(
                        "Could not confirm %d reused Testmon results", len(invalidated)
                    )
                    session.exitstatus = pytest.ExitCode.TESTS_FAILED
        except SessionError as error:
            LOG.error("Could not confirm reused Testmon results: %s", error)
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        finally:
            LOG.info(
                "Testmon live reuse: %d tests, %d confirmed",
                len(self.used),
                len(valid),
            )


class CompletedObservations:
    """Hold a pass until pytest has reported every fixture finalizer it used."""

    def __init__(self, restored: Callable[[str], bool] | None = None):
        self.restored = restored
        self.fixtures: dict[str, set[str]] = {}
        self.closed: dict[str, tuple[str, bool]] = {}
        self.safe_phases: dict[str, dict[str, bool]] = {}
        self.pending = {}
        self.closing_inputs = {}
        self.closed_outside_teardown: set[str] = set()
        self.closers: dict[str, set[str]] = defaultdict(set)
        self.waiters: dict[str, set[str]] = defaultdict(set)
        self._spool = None

    def close(self) -> None:
        if self._spool is not None:
            self._spool.close()
            self._spool = None

    def record(self, report: pytest.TestReport) -> None:
        xfail = hasattr(report, "wasxfail")
        passed = report.passed and not xfail
        if required := getattr(report, "testmon_required_fixtures", ()):
            self.fixtures.setdefault(report.nodeid, set()).update(required)
            # A closer's fingerprints may arrive before its users' in the same batch.
            for fixture in required:
                self.waiters[fixture].add(report.nodeid)
        phases = self.safe_phases.setdefault(report.nodeid, {})
        phases[report.when] = phases.get(report.when, True) and passed
        for fixture in getattr(report, "testmon_closed_fixtures", ()):
            if fixture not in self.waiters:
                continue
            # A skipped setup can still have finalized the previous parameter cleanly.
            self.closed[fixture] = (report.nodeid, not report.failed and not xfail)
            self.closers[report.nodeid].add(fixture)
            if report.when != "teardown":
                self.closed_outside_teardown.add(report.nodeid)

    def _write(self, record: DepsNOutcomes) -> int:
        if self._spool is None:
            # An unnamed scratch file recycles deleted pages while a session fixture stays open.
            self._spool = sqlite3.connect("")
            self._spool.execute("CREATE TABLE pending (payload BLOB NOT NULL)")
        data = zlib.compress(json.dumps(record, separators=(",", ":")).encode(), 1)
        key = self._spool.execute("INSERT INTO pending VALUES (?)", (data,)).lastrowid
        assert key is not None
        return key

    def _read(self, location: int) -> DepsNOutcomes:
        assert self._spool is not None
        row = self._spool.execute(
            "SELECT payload FROM pending WHERE rowid = ?", (location,)
        ).fetchone()
        return json.loads(zlib.decompress(row[0]))

    def _discard(self, location: int) -> None:
        assert self._spool is not None
        self._spool.execute("DELETE FROM pending WHERE rowid = ?", (location,))

    def _release(self, name, fixtures):
        for fixture in fixtures:
            users = self.waiters[fixture]
            users.remove(name)
            if users:
                continue
            del self.waiters[fixture]
            if closure := self.closed.pop(fixture, None):
                closer, _ = closure
                self.closers[closer].remove(fixture)
                if not self.closers[closer]:
                    del self.closers[closer]
                    if closer in self.closing_inputs:
                        self._discard(self.closing_inputs.pop(closer))
                    self.closed_outside_teardown.discard(closer)

    def accept_batches(self, fingerprints, teardowns=None):
        """One session finalizer may release thousands of results at once."""
        ready = self._ready(fingerprints, teardowns)
        yield from result_batches(ready, limit=TEST_BATCH_SIZE)

    def accept(self, fingerprints):
        return dict(self._ready(fingerprints))

    def _ready(
        self, fingerprints, teardowns=None
    ) -> Iterator[tuple[str, DepsNOutcomes]]:
        recheck = set()
        for name, record in fingerprints.items():
            phases = self.safe_phases.pop(name, {})
            fixtures = self.fixtures.pop(name, set())
            complete = bool(record["deps"]) and all(
                dep["fsha"] for dep in record["deps"]
            )
            passed = (
                complete
                and (self.restored is None or not self.restored(name))
                and all(phases.get(phase) for phase in ("setup", "call", "teardown"))
            )
            closing = self.closers.get(name)
            if closing:
                # Parameter switches can close fixtures during setup. Keep the full graph then.
                if (
                    teardowns
                    and name in teardowns
                    and name not in self.closed_outside_teardown
                ):
                    self.closing_inputs[name] = self._write(teardowns[name])
                else:
                    self.closing_inputs[name] = self._write(record)
                for fixture in closing:
                    recheck.update(self.waiters[fixture])
            if passed and fixtures:
                self.pending[name] = (self._write(record), fixtures)
                recheck.add(name)
            else:
                self._release(name, fixtures)
                if passed:
                    record = record.copy()
                    record["completed"] = True
                yield name, record
        for name in recheck:
            if name not in self.pending:
                continue
            location, required = self.pending[name]
            if not all(fixture in self.closed for fixture in required):
                continue
            record = self._read(location)
            closures = [self.closed[fixture] for fixture in required]
            if not all(passed for _, passed in closures):
                # The fixture made this result unusable, including for frozen selection.
                result = record.copy()
                result["failed"] = True
            elif all(closer in self.closing_inputs for closer, _ in closures):
                dependencies = list(record["deps"])
                for closer in {closer for closer, _ in closures}:
                    dependencies.extend(self._read(self.closing_inputs[closer])["deps"])
                # More than one identity on a path is ambiguous, so do not publish a pass.
                by_file = {}
                for dep in dependencies:
                    key = dep["filename"]
                    if not dep["fsha"] or (
                        key in by_file and by_file[key]["fsha"] != dep["fsha"]
                    ):
                        result = record.copy()
                        result["deps"] = dependencies
                        break
                    if key in by_file:
                        dep = dict(
                            dep,
                            method_checksums=sorted(
                                set(by_file[key]["method_checksums"])
                                | set(dep["method_checksums"])
                            ),
                        )
                    by_file[key] = dep
                else:
                    result = record.copy()
                    result["completed"] = True
                    result["deps"] = list(by_file.values())
            else:
                continue
            self._discard(location)
            del self.pending[name]
            self._release(name, required)
            yield name, result
        if not self.pending and not self.closing_inputs:
            self.close()
