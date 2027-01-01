"""Collect each file on its assigned xdist worker while keeping pytest discovery."""

from collections import defaultdict, deque
from collections.abc import Callable, Mapping, Sequence
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
from statistics import median
from threading import Thread
from typing import TYPE_CHECKING, TypedDict, final

import pytest
from execnet import XSpec
from xdist.scheduler.loadfile import LoadFileScheduling
from xdist.workermanage import WorkerController, parse_tx_spec_config

from testmon.collection_contract import collect_contract, read_contract, write_contract

if TYPE_CHECKING:
    from testmon.testmon_core import TestmonData

WORKER_PLAN = "testmon_collection_shard"
SLOTS = pytest.StashKey[dict[int, tuple[object, int]]]()
PLAN = pytest.StashKey[dict]()
SESSION = pytest.StashKey[pytest.Session]()
CANONICAL = pytest.StashKey[dict[str, str]]()
CONTRACT_REPORT = "Testmon collection contract"
SHARED_COLLECTION = "testmon-shared-collection"
SHARED_PLAN = "testmon_shared_collection"


class SharedAssignment(TypedDict):
    slot: int
    width: int
    owners: dict[str, int]


def homogeneous_local_workers(specs: Sequence[XSpec]) -> bool:
    def settings(spec):
        return {
            key: value
            for key, value in vars(spec).items()
            if key not in {"_spec", "id"}
        }

    return bool(specs) and all(
        spec.popen
        and not (spec.via or spec.python or spec.chdir or spec.env)
        and settings(spec) == settings(specs[0])
        for spec in specs
    )


def can_share_collection(
    config: pytest.Config, *, explicit_files: bool = False
) -> bool:
    paths = [
        (config.invocation_params.dir / path).resolve()
        for path in (
            argument.partition("::")[0] if explicit_files else argument
            for argument in config.args
        )
    ]
    specs = [XSpec(spec) for spec in parse_tx_spec_config(config)]
    return (
        len(specs) > 1
        and homogeneous_local_workers(specs)
        and all(
            path.is_relative_to(config.rootpath)
            and (path.is_dir() or (explicit_files and path.is_file()))
            for path in paths
        )
        and not config.getoption("pyargs", default=False)
        and not config.getoption("lf", default=False)
        and not config.getoption("keepduplicates", default=False)
    )


@final
class SharedCollection:
    """Distribute ordinary pytest discovery by file and keep a slot on replacement."""

    def __init__(
        self,
        config: pytest.Config,
        data: "TestmonData",
        weights: Callable[[], dict[str, float]],
        *,
        whole_project: bool,
        continue_after_collection_error: bool,
    ) -> None:
        self.data = data
        self.weights = weights
        self.whole_project = whole_project
        self.continue_after_collection_error = continue_after_collection_error
        self.width = len(parse_tx_spec_config(config))
        self.slots: dict[int, tuple[XSpec, int]] = {}
        self.raw_by_slot: dict[int, list[str]] = {}
        self.owners: dict[str, int] | None = None
        self.failed = False
        self.session: pytest.Session | None = None

    def pytest_sessionstart(self, session: pytest.Session) -> None:
        self.session = session

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node: WorkerController) -> None:
        spec = node.gateway.spec
        _, slot = self.slots.setdefault(id(spec), (spec, len(self.slots)))
        if self.owners is None:
            self.owners = weighted_owners(self.weights(), self.width)
        assignment: SharedAssignment = {
            "slot": slot,
            "width": self.width,
            "owners": self.owners,
        }
        node.workerinput[SHARED_PLAN] = assignment
        node.workerinput["testmon_report_collected"] = True

    def slot(self, node: WorkerController) -> int:
        return self.slots[id(node.gateway.spec)][1]

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self.failed |= report.failed

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: WorkerController, error: object | None) -> None:
        if error is None:
            names = node.workeroutput.get("testmon_collected")
            if names is not None:
                self.raw_by_slot[self.slot(node)] = names

    @pytest.hookimpl(optionalhook=True)
    def pytest_handlecrashitem(self, crashitem: str, report: pytest.TestReport) -> None:
        records, dependencies = self.data.get_tests_fingerprints(
            {crashitem: {}}, {crashitem: {report.when: report}}
        )
        self.data.save_test_execution_file_fps(records, dependencies)

    def remember_runnable(self, cases: Sequence[str]) -> None:
        if not self.failed:
            self.data.sync_db_fs_tests(retain=set(cases), complete=False)

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self) -> None:
        if self.failed or len(self.raw_by_slot) != self.width:
            return
        self.data.sync_db_fs_tests(
            retain={case for shard in self.raw_by_slot.values() for case in shard},
            whole_project=self.whole_project,
        )


@final
class SharedCollectionWorker:
    def __init__(self, assignment: SharedAssignment) -> None:
        self.assignment = assignment

    def owns(self, path: str) -> bool:
        owner = self.assignment["owners"].get(path)
        if owner is None:
            owner = default_owner(path, self.assignment["width"])
        return owner == self.assignment["slot"]

    @pytest.hookimpl(tryfirst=True)
    def pytest_ignore_collect(
        self, collection_path: Path, config: pytest.Config
    ) -> bool | None:
        if (
            not collection_path.is_relative_to(config.rootpath)
            or not collection_path.is_file()
        ):
            return None
        path = collection_path.relative_to(config.rootpath).as_posix()
        return True if not self.owns(path) else None


class CollectionSafety:
    def __init__(self) -> None:
        self.failed = False
        self.contract_failed = False

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        self.failed = self.failed or report.failed
        self.contract_failed = self.contract_failed or (
            report.failed and report.nodeid == CONTRACT_REPORT
        )


def weighted_owners(durations: Mapping[str, float], width: int) -> dict[str, int]:
    weights = defaultdict(float)
    for case, seconds in durations.items():
        if "::" in case:
            weights[case.split("::", 1)[0]] += seconds
    loads = [0.0] * width
    owners = {}
    typical = median([weight for weight in weights.values() if weight > 0] or [1.0])
    for path in sorted(weights, key=lambda name: (-weights[name], name)):
        slot = min(range(width), key=loads.__getitem__)
        owners[path] = slot
        loads[slot] += weights[path] or typical
    return owners


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--testmon-collection-contract",
        type=Path,
        help="Write an independent collection contract, or verify a sharded run against it",
    )


def pytest_configure(config: pytest.Config) -> None:
    if hasattr(config, "workerinput") or os.environ.get("TESTMON_V2_PROOF_REPAIR"):
        return
    contract = config.getoption("testmon_collection_contract")
    if config.getoption("collectonly"):
        if contract is None:
            raise pytest.UsageError(
                "Collecting a Testmon contract requires an output path"
            )
        contract.unlink(missing_ok=True)
        return
    if contract is not None:
        config.stash[CANONICAL] = read_contract(contract)
    elif os.environ.get("TESTMON_V2_PROOF_WORKER"):
        raise pytest.UsageError(
            "Isolated Testmon workers require a collection contract"
        )
    if config.getoption("dist") != "loadfile" or not parse_tx_spec_config(config):
        raise pytest.UsageError("Testmon sharded collection requires xdist loadfile")
    if any(
        not (config.invocation_params.dir / argument).is_dir()
        for argument in config.args
    ):
        raise pytest.UsageError(
            "Testmon sharded collection requires directory arguments"
        )
    config.stash[SLOTS] = {}
    config.pluginmanager.register(CollectionSafety(), "testmon-shard-collection-safety")


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_setupnodes(config: pytest.Config, specs: Sequence[XSpec]) -> None:
    if SLOTS not in config.stash:
        return
    launcher = os.environ.get("TESTMON_V2_PROOF_WORKER")
    if not launcher or any(spec.popen and spec.python == launcher for spec in specs):
        return
    ordinary = [spec for spec in specs if spec.popen and spec.python is None]
    if len(ordinary) < 2:
        raise pytest.UsageError(
            "The sealed launcher needs at least two standard local worker slots"
        )
    ordinary[-1].python = launcher


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node: WorkerController) -> None:
    if SLOTS not in node.config.stash:
        return
    slots = node.config.stash[SLOTS]
    spec = node.gateway.spec
    _, slot = slots.setdefault(id(spec), (spec, len(slots)))
    select = node.config.pluginmanager.get_plugin("TestmonSelect")
    if PLAN not in node.config.stash:
        width = len(parse_tx_spec_config(node.config))
        durations = select.avg_durations if select else {}
        plan = {"ordinary": list(range(width)), "sealed": [], "proof_files": []}
        if launcher := os.environ.get("TESTMON_V2_PROOF_WORKER"):
            proofs = node.config.pluginmanager.get_plugin("testmon-v2-proof-events")
            if proofs is None or not proofs.manifests:
                raise pytest.UsageError(
                    "Isolated Testmon workers require a proof manifest"
                )
            sealed = [
                index
                for index, candidate in enumerate(node.nodemanager.specs)
                if candidate.popen and candidate.python == launcher
            ]
            ordinary = [index for index in range(width) if index not in sealed]
            if not sealed or not ordinary:
                raise pytest.UsageError(
                    "Mixed Testmon collection requires ordinary and isolated workers"
                )
            proof_files = sorted({case.partition("::")[0] for case in proofs.manifests})
            plan.update(ordinary=ordinary, sealed=sealed, proof_files=proof_files)
        owners = {}
        for pool, proof_pool in ((plan["ordinary"], False), (plan["sealed"], True)):
            if not pool:
                continue
            pool_durations = {
                case: seconds
                for case, seconds in durations.items()
                if (case.partition("::")[0] in plan["proof_files"]) == proof_pool
            }
            owners.update(
                {
                    path: pool[index]
                    for path, index in weighted_owners(
                        pool_durations, len(pool)
                    ).items()
                }
            )
        node.config.stash[PLAN] = {**plan, "owners": owners}
    plan = {"slot": slot, **node.config.stash[PLAN]}
    node.workerinput[WORKER_PLAN] = plan
    if CANONICAL in node.config.stash:
        deselected_files = set()
        deselected_tests = set()
        if select and node.config.testmon_config.select:
            select.preserve_managed_proof_tests()
            deselected_files.update(select.deselected_files)
            deselected_tests.update(select.deselected_tests)
        node.workerinput["testmon_collection_contract"] = {
            case: digest
            for case, digest in node.config.stash[CANONICAL].items()
            if case not in deselected_tests
            and case.partition("::")[0] not in deselected_files
            and collection_owner(case.partition("::")[0], plan) == slot
        }


@lru_cache(maxsize=4096)
def default_owner(path: str, width: int) -> int:
    return int.from_bytes(sha256(path.encode()).digest()[:8], "big") % width


def collection_owner(path: str, plan: dict) -> int:
    if path in plan["owners"]:
        return plan["owners"][path]
    pool = plan["sealed"] if path in plan["proof_files"] else plan["ordinary"]
    return pool[default_owner(path, len(pool))]


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    plan = getattr(config, "workerinput", {}).get(WORKER_PLAN)
    if not plan or not collection_path.is_file():
        return None
    path = collection_path.relative_to(config.rootpath).as_posix()
    return True if collection_owner(path, plan) != plan["slot"] else None


def pytest_sessionstart(session: pytest.Session) -> None:
    if not hasattr(session.config, "workerinput"):
        session.config.stash[SESSION] = session


@pytest.hookimpl(tryfirst=True)
def pytest_collection_finish(session: pytest.Session) -> None:
    config = session.config
    worker = getattr(config, "workerinput", None)
    if worker is None:
        if config.getoption("collectonly") and not session.testsfailed:
            write_contract(config.getoption("testmon_collection_contract"), session)
        return
    expected = worker.get("testmon_collection_contract")
    if expected is None:
        return
    try:
        actual = collect_contract(session)
        if actual.keys() != expected.keys():
            missing = sorted(expected.keys() - actual.keys())[:4]
            added = sorted(actual.keys() - expected.keys())[:4]
            raise pytest.UsageError(
                f"Testmon collection changed: missing {missing}, added {added}"
            )
        changed = sorted(case for case in actual if actual[case] != expected[case])
        if changed:
            raise pytest.UsageError(
                f"Testmon fixtures or execution markers changed: {changed[:4]}"
            )
    except pytest.UsageError as error:
        session.items.clear()
        config.hook.pytest_collectreport(
            report=pytest.CollectReport(
                nodeid=CONTRACT_REPORT, outcome="failed", longrepr=str(error), result=[]
            )
        )


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config: pytest.Config, log) -> "ShardedLoadFile | None":
    return ShardedLoadFile(config, log) if SLOTS in config.stash else None


@pytest.hookimpl(optionalhook=True)
def pytest_handlecrashitem(crashitem: str, report: pytest.TestReport, sched) -> None:
    if not isinstance(sched, ShardedLoadFile):
        return
    data = getattr(sched.config, "testmon_data", None)
    if data is not None and sched.config.testmon_config.collect:
        failure = data.get_tests_fingerprints(
            {crashitem: {}}, {crashitem: {report.when: report}}
        )
        data.save_test_execution_file_fps(failure)


class ShardedLoadFile(LoadFileScheduling):
    LOOKAHEAD = 2

    def __init__(self, config: pytest.Config, log) -> None:
        super().__init__(config, log)
        self.events = config.pluginmanager.get_plugin("testmon-v2-proof-events")
        self.slot_collections: dict[int, list[str]] = {}
        self.pending: dict[int, deque[str]] = {}
        self.inflight: dict[WorkerController, deque[str]] = {}
        self.indexes: dict[WorkerController, dict[str, int]] = {}
        self.finished: set[str] = set()
        self.planning = False

    @property
    def collection_is_completed(self) -> bool:
        return len(self.slot_collections) == self.numnodes

    @property
    def has_pending(self) -> bool:
        return self.collection is not None and not self.tests_finished

    @property
    def tests_finished(self) -> bool:
        return (
            self.collection is not None
            and not self.planning
            and len(self.finished) == len(self.collection)
        )

    @staticmethod
    def slot(node: WorkerController) -> int:
        return node.workerinput[WORKER_PLAN]["slot"]

    def add_node_collection(
        self,
        node: WorkerController,
        collection: Sequence[str],
        group_names: Sequence[str | None] | None = None,
    ) -> None:
        # xdist 3.9 forwards loadgroup metadata to every scheduler. We group by file.
        del group_names
        items = list(collection)
        plan = node.workerinput[WORKER_PLAN]
        if plan["sealed"] and any(
            collection_owner(self._split_scope(case), plan) != self.slot(node)
            for case in items
        ):
            raise pytest.UsageError("A test was collected on the wrong worker")
        original = self.slot_collections.setdefault(self.slot(node), items)
        if original != items:
            raise pytest.UsageError(
                f"Replacement changed the collection for worker slot {self.slot(node)}"
            )
        self.registered_collections[node] = items
        self.indexes[node] = {case: index for index, case in enumerate(items)}
        self.inflight[node] = deque()

    def schedule(self) -> None:
        safety = self.config.pluginmanager.get_plugin("testmon-shard-collection-safety")
        assert isinstance(safety, CollectionSafety)
        if safety.contract_failed:
            self.collection = []
            for node in self.nodes:
                node.shutdown()
            return
        if self.collection is None:
            self.collection = [
                case for items in self.slot_collections.values() for case in items
            ]
            self._initialize(safety)
        self.config.stash[SESSION].testscollected = len(self.collection)
        for node in self.nodes:
            self._dispatch(node)

    def _initialize(self, safety: CollectionSafety) -> None:
        assert self.collection is not None
        if len(set(self.collection)) != len(self.collection):
            raise pytest.UsageError(
                "More than one Testmon shard collected the same test"
            )
        owners = {}
        groups = {}
        for slot, cases in self.slot_collections.items():
            self.pending[slot] = deque()
            for case in cases:
                scope = self._split_scope(case)
                if owners.setdefault(scope, slot) != slot:
                    raise pytest.UsageError(f"More than one worker slot owns {scope}")
                groups.setdefault(scope, []).append(case)

        data = getattr(self.config, "testmon_data", None)
        if (
            data is not None
            and self.config.testmon_config.collect
            and not safety.failed
        ):
            # Workers report runnable tests only, after deselection.
            data.sync_db_fs_tests(retain=set(self.collection), complete=False)

        def start_ready(scopes: list[str]) -> None:
            for scope in scopes:
                self.pending[owners[scope]].extend(groups.pop(scope))
            for node in self.nodes:
                self._dispatch(node)

        if self.events:
            self.events.bind_collection(self.collection)
            remaining = {
                scope: sum(case in self.events.manifests for case in cases)
                for scope, cases in groups.items()
            }

            def after_lookup(names: list[str]) -> None:
                ready = []
                for name in names:
                    scope = self._split_scope(name)
                    remaining[scope] -= 1
                    if not remaining[scope]:
                        ready.append(scope)
                start_ready(ready)

            self.planning = True
            try:
                self.events.plan(
                    self.collection,
                    before_lookup=lambda: start_ready(
                        [scope for scope, count in remaining.items() if not count]
                    ),
                    after_lookup=after_lookup,
                )
            finally:
                self.planning = False
            if self.events.joined:
                Thread(target=self.events.watch_joined, daemon=True).start()
        start_ready(list(groups))

    def _dispatch(self, node: WorkerController) -> None:
        if node.shutting_down or node not in self.indexes:
            return
        pending = self.pending[self.slot(node)]
        inflight = self.inflight[node]
        indexes = []
        while pending and len(inflight) < self.LOOKAHEAD:
            case = self._take_pending(node, pending)
            if self.events and self.events.reuse_before_dispatch(case):
                self.finished.add(case)
                continue
            if self.events:
                self.events.dispatched_files.add(self._split_scope(case))
            inflight.append(case)
            indexes.append(self.indexes[node][case])
        if indexes:
            node.send_runtest_some(indexes)
        if not self.planning and not pending:
            node.shutdown()

    def _take_pending(self, node: WorkerController, pending: deque[str]) -> str:
        return pending.popleft()

    def mark_test_complete(
        self, node: WorkerController, item_index: int, duration: float = 0
    ) -> None:
        case = self.registered_collections[node][item_index]
        self.inflight[node].remove(case)
        self.finished.add(case)
        self._dispatch(node)

    def remove_node(self, node: WorkerController) -> str | None:
        del self.assigned_work[node]
        self.registered_collections.pop(node, None)
        self.indexes.pop(node, None)
        abandoned = self.inflight.pop(node, ())
        if abandoned:
            self.pending[self.slot(node)].extendleft(reversed(abandoned))
            return abandoned[0]
        return None
