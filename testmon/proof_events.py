"""Opt-in deployment capability for the separately versioned CI proof API."""

import json
import logging
import os
import subprocess
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPException
from itertools import islice
from pathlib import Path
from queue import SimpleQueue
from random import uniform
from threading import Event, Lock
from time import perf_counter
from uuid import uuid4

import pytest
from _pytest.junitxml import mangle_test_address

from testmon.proof_manifest import expand_file_manifests, valid_manifest


log = logging.getLogger(__name__)

# A down, busy or garbled proof API must never fail a run: the tests just execute.
API_ERRORS = (OSError, HTTPException, ValueError)
MAX_CERTIFICATES_PER_REQUEST = 64


@dataclass
class PendingCertification:
    manifest: dict
    junit: str
    joined_fingerprint: str | None
    batchable: bool
    withdrawal: bool
    future: Future


def checkout_matches(root: Path, revision: str) -> bool:
    try:
        git = ["git", "-C", str(root)]
        current = subprocess.check_output(
            [*git, "rev-parse", "--verify", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).strip()
        return current == revision and not subprocess.check_output(
            [
                *git,
                "--no-optional-locks",
                "status",
                "--porcelain=v1",
                "--untracked-files=normal",
                "--ignore-submodules=none",
            ],
            stderr=subprocess.DEVNULL,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False


class SharedFixtureReports:
    def __init__(self):
        self.active = {}
        self.closed = []

    def pytest_fixture_post_finalizer(self, fixturedef):
        if identity := self.active.pop(fixturedef, None):
            self.closed.append(identity)

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        # xdist carries custom report attributes back to the proof publisher.
        report = outcome.get_result()
        if call.when != "teardown":
            request = getattr(item, "_request", None)
            fixtures = getattr(request, "_fixture_defs", {})
            identities = []
            for fixture in fixtures.values():
                if fixture.scope != "function":
                    if fixture.cached_result is None:
                        # A fixture lifetime we could not observe must not release proofs.
                        identities.append(uuid4().hex)
                    else:
                        if fixture not in self.active:
                            self.active[fixture] = uuid4().hex
                        identities.append(self.active[fixture])
            if identities:
                report.testmon_required_fixtures = identities
        if self.closed:
            report.testmon_closed_fixtures, self.closed = self.closed, []


class ProofEvents:
    def __init__(self, endpoint, key, manifest, *, published=False, ci_checkout=None):
        self.endpoint = endpoint.rstrip("/")
        self.key = key
        self.manifests = manifest
        self.managed_files = {key for key in manifest if "::" not in key}
        self.published = published
        self.ci_checkout = ci_checkout
        self.owner = uuid4().hex
        self.owned = set()
        self.joined = set()
        self.reused = set()
        self.reused_before_dispatch = set()
        self.collected_files = Counter()
        self.dispatched_files = set()
        self.phases = {}
        self.reports = []
        self.test_fixtures = defaultdict(set)
        self.fixture_outcomes = {}
        self.pending_fixtures = {}
        self.fixture_waiters = defaultdict(set)
        self.failed = set()
        self.withdrawals = []
        self.unavailable = False
        self.publisher = ThreadPoolExecutor(max_workers=1)
        self.pending_certificates: deque[PendingCertification] = deque()
        self.publisher_lock = Lock()
        self.publisher_draining = False
        self.requested = set()
        self.only_proofs = False
        self.certified = []
        self.fingerprints = {}
        self.ineligible = set()
        self.available = set()
        self.initial_lookup_hits = set()
        self.initial_lookup_seconds = 0.0
        self.notifications = SimpleQueue()
        self.stop_watching = Event()

    def request(self, operation, payload):
        return urllib.request.Request(
            f"{self.endpoint}/{operation}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "x-api-key": self.key},
        )

    def call(self, operation, payload):
        with urllib.request.urlopen(
            self.request(operation, payload), timeout=15
        ) as response:
            return json.load(response)

    def try_call(self, operation, payload, *, withdrawal=False):
        """Avoid optional work during an outage and still report failed proofs."""
        if self.unavailable and not withdrawal:
            return None
        try:
            return self.call(operation, payload)
        except API_ERRORS as error:
            # A refused request (4xx other than 429) says nothing about the next one.
            code = getattr(error, "code", None)
            if not withdrawal:
                self.unavailable = code is None or code == 429 or code >= 500
            log.warning("Testmon proof %s failed; running tests: %s", operation, error)
            return None

    def decisions(self, names, call):
        payload = {"manifests": [self.manifests[name] for name in names]}
        if self.published:
            return call("lookup", payload)
        return call("plan", dict(payload, owner=self.owner))

    def decision_state(self, result):
        if self.published:
            return "reused" if result.get("evidence") else "joined"
        return result.get("state")

    def bind_collection(self, nodeids):
        if self.managed_files:
            self.manifests = expand_file_manifests(self.manifests, nodeids)
            self.managed_files.clear()

    def plan(self, nodeids, *, before_lookup=None, after_lookup=None):
        self.bind_collection(nodeids)
        collected = set(nodeids)
        self.collected_files = Counter(
            nodeid.partition("::")[0] for nodeid in collected
        )
        self.requested = self.manifests.keys() & collected
        self.only_proofs = bool(collected) and collected <= self.manifests.keys()
        missing = self.manifests.keys() - collected
        if missing:
            raise pytest.UsageError(
                f"Managed proof tests were not collected: {sorted(missing)[0]}"
            )
        # Bind both reuse and publication to the actual collected test.
        for node, manifest in self.manifests.items():
            *parents, name = mangle_test_address(node)
            if (
                manifest["fact"] != node
                or manifest["classname"] != ".".join(parents)
                or manifest["name"] != name
            ):
                raise pytest.UsageError(f"Proof identity does not match {node}")
        requested = [node for node in nodeids if node in self.manifests]
        if self.ci_checkout is not None and requested:
            _, revision = self.ci_checkout
            if checkout_matches(*self.ci_checkout):
                eligible = [
                    node
                    for node in requested
                    if self.manifests[node]["revision"] == revision
                ]
            else:
                eligible = []
            if len(eligible) != len(requested):
                self.ineligible.update(set(requested).difference(eligible))
                log.warning(
                    "Running %d managed tests without proofs because the CI checkout did not match",
                    len(requested) - len(eligible),
                )
            requested = eligible
        if requested and before_lookup is not None:
            before_lookup()
        started = perf_counter()
        for offset in range(0, len(requested), 64):
            names = requested[offset : offset + 64]
            results = self.decisions(names, self.try_call)
            if results is not None:
                self._record_plan(names, results)
            if after_lookup is not None:
                after_lookup(names)
        self.initial_lookup_seconds = perf_counter() - started

    def _record_plan(self, names, results):
        if len(results) != len(names):
            raise pytest.UsageError("Incomplete proof plan")
        for name, decision in zip(names, results, strict=True):
            state = self.decision_state(decision)
            self.fingerprints[name] = decision["fingerprint"]
            if state == "reused":
                self.available.add(name)
                self.initial_lookup_hits.add(name)
            elif state == "claimed":
                self.owned.add(name)
            elif state == "joined":
                self.joined.add(name)
            else:
                raise pytest.UsageError(f"Unexpected proof status: {state}")

    def watch_joined(self):
        requested = {self.fingerprints[node]: node for node in self.joined}
        pending = dict(sorted(requested.items()))
        interval = 0.25
        delay = interval
        while pending and not self.stop_watching.is_set():
            # Each watch starts with a fresh view of the requested fingerprints.
            keys = list(islice(pending, 16))
            payload = {"fingerprints": keys}
            if self.published:
                payload["published"] = True
            request = self.request("watch", payload)
            try:
                with urllib.request.urlopen(request, timeout=7) as response:
                    for line in response:
                        if self.stop_watching.is_set():
                            return
                        if not line.startswith(b"data:"):
                            continue
                        try:
                            proof = json.loads(line[len(b"data:") :])
                        except ValueError:
                            continue
                        if not isinstance(proof, dict):
                            continue
                        key = proof.get("fingerprint")
                        evidence = proof.get("evidence")
                        if key in keys and isinstance(evidence, str) and evidence:
                            node = pending.pop(key, None)
                            if node is not None:
                                self.notifications.put(node)
            except API_ERRORS as error:
                if isinstance(error, urllib.error.HTTPError):
                    if error.code < 500 and error.code not in (408, 429):
                        log.warning("Testmon proof watch was rejected: %s", error)
                        return
                if delay == interval:
                    log.warning("Testmon proof watch disconnected; retrying: %s", error)
                delay = min(delay * 2, 5)
            else:
                delay = interval
            # Rotate unfinished keys even after a failed request.
            for key in keys:
                if key in pending:
                    pending[key] = pending.pop(key)
            if pending:
                self.stop_watching.wait(uniform(delay * 0.75, delay))

    def reuse_before_dispatch(self, nodeid):
        while not self.notifications.empty():
            self.available.add(self.notifications.get_nowait())
        if nodeid not in self.available:
            return False
        self.reused.add(nodeid)
        self.reused_before_dispatch.add(nodeid)
        return True

    def file_dispatch_reuse(self):
        reused = self.reused & self.reused_before_dispatch
        reused_by_file = Counter(nodeid.partition("::")[0] for nodeid in reused)
        initial_by_file = Counter(
            nodeid.partition("::")[0] for nodeid in reused & self.initial_lookup_hits
        )
        fully_reused = {
            filename
            for filename, count in reused_by_file.items()
            if count == self.collected_files[filename]
            and filename not in self.dispatched_files
        }
        initial = sum(
            reused_by_file[filename] == initial_by_file[filename]
            for filename in fully_reused
        )
        return {
            "collected": len(self.collected_files),
            "initial_lookup": initial,
            "after_lookup": len(fully_reused) - initial,
        }

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_make_scheduler(self, config, log):
        if config.pluginmanager.hasplugin("testmon.sharded_collection"):
            return None
        from testmon.proof_scheduler import ProofLoadFileScheduling

        return ProofLoadFileScheduling(config, log, self)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, session, config, items):
        self.plan([item.nodeid for item in items])
        removed = [item for item in items if self.reuse_before_dispatch(item.nodeid)]
        if removed:
            config.hook.pytest_deselected(items=removed)
        runnable = [item for item in items if item.nodeid not in self.reused]
        items[:] = [item for item in runnable if item.nodeid not in self.joined] + [
            item for item in runnable if item.nodeid in self.joined
        ]

    def pytest_runtest_setup(self, item):
        if self.published or item.nodeid not in self.joined:
            return
        results = self.try_call(
            "plan",
            {
                "owner": self.owner,
                "manifests": [self.manifests[item.nodeid]],
                "speculate": True,
            },
        )
        if results is None:
            return
        (result,) = results
        if result["state"] == "reused":
            self.reused.add(item.nodeid)
            pytest.skip("A verified result arrived before this test started")
        if result["state"] in ("claimed", "speculative"):
            self.owned.add(item.nodeid)

    @pytest.hookimpl(hookwrapper=True, tryfirst=True)
    def pytest_runtest_makereport(self, item, call):
        outcome = yield
        # A reused test ran nothing, so keep native testmon's recorded dependencies.
        if call.when == "teardown":
            nodes = getattr(outcome.get_result(), "nodes_files_lines", None)
            for nodeid in self.reused.intersection(nodes or ()):
                del nodes[nodeid]

    def pytest_runtest_logreport(self, report):
        for fixture in getattr(report, "testmon_closed_fixtures", ()):
            # The hook fires even when a finalizer raises. The phase verdict is authoritative.
            passed = report.passed and not hasattr(report, "wasxfail")
            self.fixture_outcomes[fixture] = passed
            for nodeid in self.fixture_waiters.pop(fixture, ()):
                waiting = self.pending_fixtures.get(nodeid)
                if waiting is None:
                    continue
                if passed:
                    waiting.discard(fixture)
                    if not waiting:
                        self.publish(self.reports, nodeid)
                        del self.pending_fixtures[nodeid]
                else:
                    del self.pending_fixtures[nodeid]
        if report.nodeid not in self.manifests:
            return
        if required := getattr(report, "testmon_required_fixtures", ()):
            self.test_fixtures[report.nodeid].update(required)
        if getattr(report, "failed", False):
            self.failed.add(report.nodeid)
        phases = self.phases.setdefault(report.nodeid, {})
        # A parent call can pass after an unsuccessful subtest in the same phase.
        phases[report.when] = (
            phases.get(report.when, True)
            and report.passed
            and not hasattr(report, "wasxfail")
        )
        if report.when != "teardown":
            return
        del self.phases[report.nodeid]
        fixtures = self.test_fixtures.pop(report.nodeid, ())
        if report.nodeid in self.failed:
            # Any runner's failure withdraws the proof, whether or not it owns it.
            self.publish(self.withdrawals, report.nodeid, failed=True)
        elif (report.nodeid in self.owned or report.nodeid in self.joined) and all(
            phases.get(phase) for phase in ("setup", "call", "teardown")
        ):
            if any(self.fixture_outcomes.get(fixture) is False for fixture in fixtures):
                return
            waiting = set(fixtures).difference(self.fixture_outcomes)
            if waiting:
                self.pending_fixtures[report.nodeid] = waiting
                for fixture in waiting:
                    self.fixture_waiters[fixture].add(report.nodeid)
            else:
                self.publish(self.reports, report.nodeid)

    def publish(self, futures, nodeid, failed=False):
        if self.published or nodeid in self.ineligible:
            return
        manifest = self.manifests[nodeid]
        suite = ET.Element("testsuite", {"tests": "1"})
        case = ET.SubElement(
            suite,
            "testcase",
            {"classname": manifest["classname"], "name": manifest["name"]},
        )
        if failed:
            ET.SubElement(case, "failure")
        future: Future = Future()
        pending = PendingCertification(
            manifest=manifest,
            junit=ET.tostring(suite, encoding="unicode"),
            joined_fingerprint=None
            if failed or nodeid in self.owned
            else self.fingerprints[nodeid],
            batchable=not failed and nodeid in self.owned,
            withdrawal=failed,
            future=future,
        )
        futures.append(future)
        with self.publisher_lock:
            self.pending_certificates.append(pending)
            if not self.publisher_draining:
                self.publisher_draining = True
                self.publisher.submit(self.drain_certificates)

    def drain_certificates(self):
        while True:
            with self.publisher_lock:
                if not self.pending_certificates:
                    self.publisher_draining = False
                    return
                batch = [self.pending_certificates.popleft()]
                while (
                    batch[0].batchable
                    and len(batch) < MAX_CERTIFICATES_PER_REQUEST
                    and self.pending_certificates
                    and self.pending_certificates[0].batchable
                ):
                    batch.append(self.pending_certificates.popleft())
            try:
                results = self.certify_pending(batch)
            except Exception as error:
                for item in batch:
                    item.future.set_exception(error)
            else:
                for item, result in zip(batch, results, strict=True):
                    item.future.set_result(result)

    def certify_pending(self, batch: list[PendingCertification]):
        if len(batch) == 1:
            item = batch[0]
            return [
                self.certify(
                    item.manifest,
                    item.junit,
                    item.joined_fingerprint,
                    withdrawal=item.withdrawal,
                )
            ]
        response = self.try_call(
            "certify-batch",
            {
                "owner": self.owner,
                "certificates": [
                    {"manifest": item.manifest, "junit": item.junit} for item in batch
                ],
            },
        )
        if response is None:
            return [None] * len(batch)
        if not isinstance(response, list) or len(response) != len(batch):
            raise pytest.UsageError("Incomplete Testmon certification response")
        outcomes = []
        for item, result in zip(batch, response, strict=True):
            if not isinstance(result, dict):
                raise pytest.UsageError("Invalid Testmon certification response")
            if result.get("error") in {"NotClaimOwner", "ProofVetoed"}:
                outcomes.append(None)
                continue
            outcome = result.get("outcome")
            if result.get("error") is not None or not isinstance(outcome, dict):
                raise pytest.UsageError("Testmon rejected a completed passing result")
            fingerprint = self.fingerprints.get(item.manifest.get("fact"))
            if fingerprint is not None and outcome.get("fingerprint") != fingerprint:
                raise pytest.UsageError("Testmon certified an unexpected fingerprint")
            outcomes.append(outcome)
        return outcomes

    def certify(self, manifest, junit, joined_fingerprint, *, withdrawal=False):
        if joined_fingerprint is not None:
            # Only try for a backup after the worker has run a clean test. The
            # controller's dispatch and the worker's setup never wait for it.
            results = self.try_call(
                "plan",
                {
                    "owner": self.owner,
                    "manifests": [manifest],
                    "speculate": True,
                },
            )
            if (
                not isinstance(results, list)
                or len(results) != 1
                or not isinstance(result := results[0], dict)
                or result.get("fingerprint") != joined_fingerprint
                or result.get("state") not in ("claimed", "speculative")
            ):
                return None
        return self.try_call(
            "certify",
            {"owner": self.owner, "manifest": manifest, "junit": junit},
            withdrawal=withdrawal,
        )

    def unverified_reuse(self):
        """Confirm consumed results after all local reports have been sent."""
        if (
            self.reused
            and self.ci_checkout is not None
            and not checkout_matches(*self.ci_checkout)
        ):
            return self.reused.copy()
        pending = sorted(self.reused)
        unverified = set()
        for offset in range(0, len(pending), 64):
            names = pending[offset : offset + 64]
            try:
                results = self.decisions(names, self.call)
            except API_ERRORS as error:
                log.warning("Could not confirm reused Testmon proofs: %s", error)
                unverified.update(pending[offset:])
                break
            if not isinstance(results, list) or len(results) != len(names):
                unverified.update(names)
                continue
            unverified.update(
                name
                for name, result in zip(names, results, strict=True)
                if not isinstance(result, dict)
                or self.decision_state(result) != "reused"
                or result.get("fingerprint") != self.fingerprints[name]
            )
        return unverified

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session):
        self.stop_watching.set()
        self.publisher.shutdown(wait=True)
        for report in self.reports:
            outcome = report.result()
            if outcome is None:
                continue
            if outcome["state"] not in ("certified", "reused"):
                raise pytest.UsageError("A proof report was not accepted")
            self.certified.append(outcome["fingerprint"])
        fully_reused = (
            session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED
            and self.only_proofs
            and self.requested
            and self.requested <= self.reused
        )
        invalidated = set()
        if session.exitstatus == pytest.ExitCode.OK or fully_reused:
            invalidated = self.unverified_reuse()
        if invalidated:
            self.reused.difference_update(invalidated)
            message = (
                f"{len(invalidated)} reused Testmon proofs could not be confirmed "
                "at completion"
            )
            terminal = session.config.pluginmanager.get_plugin("terminalreporter")
            if terminal is None:
                log.error(message)
            else:
                terminal.write_line(message, red=True)
            session.exitstatus = pytest.ExitCode.TESTS_FAILED
        elif fully_reused:
            session.exitstatus = pytest.ExitCode.OK
        receipt = os.environ.get("TESTMON_V2_PROOF_RECEIPT")
        if receipt:
            initial_reuse = len(self.reused & self.initial_lookup_hits)
            Path(receipt).write_text(
                json.dumps(
                    {
                        "reused": sorted(self.reused),
                        "initial_lookup_seconds": self.initial_lookup_seconds,
                        "dispatch_reuse": {
                            "initial_lookup": initial_reuse,
                            "after_lookup": len(self.reused) - initial_reuse,
                        },
                        "file_dispatch_reuse": self.file_dispatch_reuse(),
                        "invalidated": sorted(invalidated),
                        "certified": self.certified,
                        "fingerprints": self.fingerprints,
                        "owner": self.owner,
                        "checkout_root": str(self.ci_checkout[0])
                        if self.ci_checkout
                        else None,
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )


class RepairSelection:
    def __init__(self, nodeids):
        self.nodeids = set(nodeids)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        missing = self.nodeids.difference(item.nodeid for item in items)
        if missing:
            raise pytest.UsageError(
                f"Proof repair could not collect {sorted(missing)[0]}"
            )
        removed = [item for item in items if item.nodeid not in self.nodeids]
        if removed:
            config.hook.pytest_deselected(items=removed)
            items[:] = [item for item in items if item.nodeid in self.nodeids]


def create_events(environment, manifest, root):
    source = environment.get("TESTMON_V2_PROOF_SOURCE", "project")
    ci_checkout = None
    if (
        environment.get("GITHUB_ACTIONS") == "true"
        and environment.get("TESTMON_BACKEND") == "net"
    ):
        ci_checkout = (root, environment.get("GITHUB_SHA", ""))
    return ProofEvents(
        environment["TESTMON_V2_PROOF_URL"],
        environment["TMNET_API_KEY"],
        manifest,
        published=source == "published",
        ci_checkout=ci_checkout,
    )


def pytest_configure(config):
    repair = os.environ.get("TESTMON_V2_PROOF_REPAIR")
    if repair:
        nodeids = json.loads(repair)
        config.args[:] = nodeids
        config.pluginmanager.register(RepairSelection(nodeids))
        return
    path = os.environ.get("TESTMON_V2_PROOF_MANIFEST")
    if not path:
        return
    source = os.environ.get("TESTMON_V2_PROOF_SOURCE", "project")
    if source == "project":
        config.pluginmanager.register(SharedFixtureReports())
    if hasattr(config, "workerinput"):
        return
    if getattr(config.option, "numprocesses", 0) and config.option.dist != "loadfile":
        raise pytest.UsageError(
            "The v2 proof rollout requires --dist loadfile with xdist"
        )
    endpoint = os.environ.get("TESTMON_V2_PROOF_URL")
    key = os.environ.get("TMNET_API_KEY")
    if source not in {"project", "published"}:
        raise pytest.UsageError("Invalid Testmon proof source")
    if not endpoint or not key:
        raise pytest.UsageError(
            "The v2 proof API URL and the Testmon project key are required"
        )
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
        if not valid_manifest(manifest):
            raise ValueError(
                "expected proof entries keyed by pytest node ID or Python file"
            )
    except (OSError, ValueError) as error:
        raise pytest.UsageError(f"Invalid v2 proof manifest: {error}") from error
    config.pluginmanager.register(
        create_events(os.environ, manifest, config.rootpath),
        "testmon-v2-proof-events",
    )
