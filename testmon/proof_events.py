"""Opt-in deployment capability for the separately versioned CI proof API."""

import json
import logging
import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from itertools import islice
from pathlib import Path
from queue import SimpleQueue
from random import uniform
from threading import Event
from uuid import uuid4

import pytest
from _pytest.junitxml import mangle_test_address


log = logging.getLogger(__name__)

# A down, busy or garbled proof API must never fail a run: the tests just execute.
API_ERRORS = (OSError, HTTPException, ValueError)


class ProofEvents:
    def __init__(self, endpoint, key, manifest):
        self.endpoint = endpoint.rstrip("/")
        self.key = key
        self.manifests = manifest
        self.owner = uuid4().hex
        self.owned = set()
        self.joined = set()
        self.reused = set()
        self.phases = {}
        self.reports = []
        self.failed = set()
        self.withdrawals = []
        self.unavailable = False
        self.publisher = ThreadPoolExecutor(max_workers=1)
        self.requested = set()
        self.only_proofs = False
        self.certified = []
        self.fingerprints = {}
        self.available = set()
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

    def try_call(self, operation, payload):
        """The API response, or None once the API has stopped answering."""
        if self.unavailable:
            return None
        try:
            return self.call(operation, payload)
        except API_ERRORS as error:
            # A refused request (4xx other than 429) says nothing about the next one.
            code = getattr(error, "code", None)
            self.unavailable = code is None or code == 429 or code >= 500
            log.warning("Testmon proof %s failed; running tests: %s", operation, error)
            return None

    def plan(self, nodeids):
        collected = set(nodeids)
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
        for offset in range(0, len(requested), 64):
            names = requested[offset : offset + 64]
            results = self.try_call(
                "plan",
                {
                    "owner": self.owner,
                    "manifests": [self.manifests[name] for name in names],
                },
            )
            if results is None:
                continue
            if len(results) != len(names):
                raise pytest.UsageError("Incomplete proof plan")
            for name, decision in zip(names, results, strict=True):
                state = decision["state"]
                self.fingerprints[name] = decision["fingerprint"]
                if state == "reused":
                    self.available.add(name)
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
            request = self.request("watch", {"fingerprints": keys})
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
        return True

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_make_scheduler(self, config, log):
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
        if item.nodeid not in self.joined:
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
        if report.nodeid not in self.manifests:
            return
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
        if report.nodeid in self.failed:
            # Any runner's failure withdraws the proof, whether or not it owns it.
            self.publish(self.withdrawals, report.nodeid, failed=True)
        elif (report.nodeid in self.owned or report.nodeid in self.joined) and all(
            phases.get(phase) for phase in ("setup", "call", "teardown")
        ):
            self.publish(self.reports, report.nodeid)

    def publish(self, futures, nodeid, failed=False):
        manifest = self.manifests[nodeid]
        suite = ET.Element("testsuite", {"tests": "1"})
        case = ET.SubElement(
            suite,
            "testcase",
            {"classname": manifest["classname"], "name": manifest["name"]},
        )
        if failed:
            ET.SubElement(case, "failure")
        futures.append(
            self.publisher.submit(
                self.certify,
                manifest,
                ET.tostring(suite, encoding="unicode"),
                self.fingerprints[nodeid]
                if not failed and nodeid not in self.owned
                else None,
            )
        )

    def certify(self, manifest, junit, joined_fingerprint):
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
            "certify", {"owner": self.owner, "manifest": manifest, "junit": junit}
        )

    def unverified_reuse(self):
        """Confirm consumed results after all local reports have been sent."""
        pending = sorted(self.reused)
        unverified = set()
        for offset in range(0, len(pending), 64):
            names = pending[offset : offset + 64]
            try:
                results = self.call(
                    "plan",
                    {
                        "owner": self.owner,
                        "manifests": [self.manifests[name] for name in names],
                    },
                )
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
                or result.get("state") != "reused"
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
            Path(receipt).write_text(
                json.dumps(
                    {
                        "reused": sorted(self.reused),
                        "invalidated": sorted(invalidated),
                        "certified": self.certified,
                        "fingerprints": self.fingerprints,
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


def pytest_configure(config):
    repair = os.environ.get("TESTMON_V2_PROOF_REPAIR")
    if repair:
        nodeids = json.loads(repair)
        config.args[:] = nodeids
        config.pluginmanager.register(RepairSelection(nodeids))
        return
    path = os.environ.get("TESTMON_V2_PROOF_MANIFEST")
    if not path or hasattr(config, "workerinput"):
        return
    if getattr(config.option, "numprocesses", 0) and config.option.dist != "loadfile":
        raise pytest.UsageError(
            "The v2 proof rollout requires --dist loadfile with xdist"
        )
    endpoint = os.environ.get("TESTMON_V2_PROOF_URL")
    key = os.environ.get("TMNET_API_KEY")
    if not endpoint or not key:
        raise pytest.UsageError(
            "The v2 proof API URL and the Testmon project key are required"
        )
    try:
        manifest = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or not all(
            isinstance(node, str)
            and isinstance(value, dict)
            and {"scope", "fact", "recipe", "revision", "classname", "name", "inputs"}
            <= value.keys()
            for node, value in manifest.items()
        ):
            raise ValueError("expected manifests keyed by pytest node ID")
    except (OSError, ValueError) as error:
        raise pytest.UsageError(f"Invalid v2 proof manifest: {error}") from error
    config.pluginmanager.register(
        ProofEvents(endpoint, key, manifest), "testmon-v2-proof-events"
    )
