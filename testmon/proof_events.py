"""Opt-in deployment capability for the separately versioned CI proof API."""

import json
import logging
import os
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Thread
from uuid import uuid4

import pytest
from _pytest.junitxml import mangle_test_address


log = logging.getLogger(__name__)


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
            results = self.call(
                "plan",
                {
                    "owner": self.owner,
                    "manifests": [self.manifests[name] for name in names],
                },
            )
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
        try:
            while pending and not self.stop_watching.is_set():
                # The v2 watch accepts at most 16 fingerprints in one request.
                keys = list(pending)[:16]
                request = self.request("watch", {"fingerprints": keys})
                with urllib.request.urlopen(request, timeout=7) as response:
                    for line in response:
                        if self.stop_watching.is_set():
                            return
                        if not line.startswith(b"data:"):
                            continue
                        proof = json.loads(line[len(b"data:") :])
                        if proof.get("evidence") and proof.get("fingerprint") in keys:
                            node = pending.pop(proof["fingerprint"], None)
                            if node is not None:
                                self.notifications.put(node)
                # Rotate the current window so an unresolved fingerprint cannot starve the rest.
                for key in keys:
                    if key in pending:
                        pending[key] = pending.pop(key)
                self.stop_watching.wait(0.25)
        except (OSError, ValueError, AttributeError):
            log.warning(
                "Testmon proof watch disconnected; pending tests remain runnable",
                exc_info=True,
            )

    def reuse_before_dispatch(self, nodeid):
        while not self.notifications.empty():
            self.available.add(self.notifications.get_nowait())
        if nodeid not in self.available:
            return False
        self.reused.add(nodeid)
        return True

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_make_scheduler(self, config, log):
        from xdist.scheduler.loadfile import LoadFileScheduling

        events = self

        class ProofLoadFileScheduling(LoadFileScheduling):
            prioritized = False

            def schedule(self):
                if self.collection is None:
                    nodeids = next(iter(self.registered_collections.values()))
                    if all(
                        items == nodeids
                        for items in self.registered_collections.values()
                    ):
                        events.plan(nodeids)
                        if events.joined:
                            Thread(target=events.watch_joined, daemon=True).start()
                super().schedule()

            def _assign_work_unit(self, node):
                # Preserve xdist indices, file grouping, lookahead and crash handling.
                if not self.prioritized:
                    self.prioritized = True
                    # Cached cases do not make a joined file independently runnable.
                    deferred = events.joined | events.available
                    for scope, unit in list(self.workqueue.items()):
                        if unit.keys() <= deferred:
                            self.workqueue.move_to_end(scope)
                while self.workqueue:
                    scope, unit = next(iter(self.workqueue.items()))
                    for nodeid, complete in unit.items():
                        if not complete and events.reuse_before_dispatch(nodeid):
                            unit[nodeid] = True
                    if not all(unit.values()):
                        super()._assign_work_unit(node)
                        return
                    del self.workqueue[scope]
                node.shutdown()

        return ProofLoadFileScheduling(config, log)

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
        (result,) = self.call(
            "plan",
            {
                "owner": self.owner,
                "manifests": [self.manifests[item.nodeid]],
                "speculate": True,
            },
        )
        if result["state"] == "reused":
            self.reused.add(item.nodeid)
            pytest.skip("A verified result arrived before this test started")
        if result["state"] in ("claimed", "speculative"):
            self.owned.add(item.nodeid)

    def pytest_runtest_logreport(self, report):
        if report.nodeid not in self.owned:
            return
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
        if not all(phases.get(phase) for phase in ("setup", "call", "teardown")):
            return
        manifest = self.manifests[report.nodeid]
        suite = ET.Element("testsuite", {"tests": "1"})
        ET.SubElement(
            suite,
            "testcase",
            {"classname": manifest["classname"], "name": manifest["name"]},
        )
        self.reports.append(
            self.publisher.submit(
                self.call,
                "certify",
                {
                    "owner": self.owner,
                    "manifest": manifest,
                    "junit": ET.tostring(suite, encoding="unicode"),
                },
            )
        )

    @pytest.hookimpl(trylast=True)
    def pytest_sessionfinish(self, session):
        self.stop_watching.set()
        self.publisher.shutdown(wait=True)
        for report in self.reports:
            outcome = report.result()
            if outcome["state"] not in ("certified", "reused"):
                raise pytest.UsageError("A proof report was not accepted")
            self.certified.append(outcome["fingerprint"])
        if (
            session.exitstatus == pytest.ExitCode.NO_TESTS_COLLECTED
            and self.only_proofs
            and self.requested
            and self.requested <= self.reused
        ):
            session.exitstatus = pytest.ExitCode.OK
        receipt = os.environ.get("TESTMON_V2_PROOF_RECEIPT")
        if receipt:
            Path(receipt).write_text(
                json.dumps(
                    {
                        "reused": sorted(self.reused),
                        "certified": self.certified,
                        "fingerprints": self.fingerprints,
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )


def pytest_configure(config):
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
