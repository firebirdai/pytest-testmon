"""Incremental dispatch for the proof-aware xdist loadfile scheduler."""

from collections import deque
from collections.abc import Sequence
from hashlib import sha256
from itertools import chain, islice
from threading import Thread
from typing import TYPE_CHECKING, TypeVar, final

from pytest import Config
from _pytest.terminal import TerminalReporter
from xdist.remote import Producer
from xdist.scheduler.loadfile import LoadFileScheduling
from xdist.workermanage import WorkerController

from testmon.live_results import LOOKUP_SIZE
from testmon.sharded_collection import SHARED_COLLECTION, SharedCollection

if TYPE_CHECKING:
    from typing_extensions import override

    from testmon.live_results import LiveResults
    from testmon.proof_events import ProofEvents
else:
    _Method = TypeVar("_Method")

    def override(method: _Method) -> _Method:
        return method


class IncrementalLoadFileScheduling(LoadFileScheduling):
    # xdist reads the next index before it starts the current test.
    LOOKAHEAD = 2

    def __init__(self, config: Config, log: Producer) -> None:
        super().__init__(config, log)
        self._unassigned: deque[tuple[str, deque[str]]] = deque()
        self._remainder: dict[WorkerController, tuple[str, deque[str]]] = {}
        self._indices: dict[str, int] = {}
        self._priming_workers = False

    @property
    def tests_finished(self) -> bool:
        return not (self._unassigned or self._remainder) and super().tests_finished

    @property
    def has_pending(self) -> bool:
        return bool(self._unassigned or self._remainder) or super().has_pending

    def schedule(self) -> None:
        if self.collection is None:
            if not self._check_nodes_have_same_collection():
                return
            self.collection = list(next(iter(self.registered_collections.values())))
            self._indices = {
                nodeid: index for index, nodeid in enumerate(self.collection)
            }
            groups: dict[str, deque[str]] = {}
            for nodeid in self.collection:
                groups.setdefault(self._split_scope(nodeid), deque()).append(nodeid)
            self.prepare_groups(groups)
        for node in self.nodes:
            self._reschedule(node)

    def prepare_groups(self, groups: dict[str, deque[str]]) -> None:
        self._unassigned.extend(groups.items())

    def reuse(self, scope: str, nodeid: str) -> bool:
        return False

    def plan_ahead(self) -> None:
        pass

    def take_group(
        self, _node: WorkerController | None = None, /
    ) -> tuple[str, deque[str]] | None:
        return self._unassigned.popleft()

    def item_index(self, _node: WorkerController, nodeid: str, /) -> int:
        return self._indices[nodeid]

    def has_group_for(self, _node: WorkerController, /) -> bool:
        return bool(self._unassigned)

    def _reschedule(self, node: WorkerController) -> None:
        if node.shutting_down or node not in self.registered_collections:
            return
        assigned = self.assigned_work[node]
        slots = self.LOOKAHEAD - self._pending_of(assigned)
        indices = []
        while slots > 0:
            if node not in self._remainder:
                if not self._unassigned:
                    break
                group = self.take_group(node)
                if group is None:
                    break
                self._remainder[node] = group
            scope, remaining = self._remainder[node]
            nodeid = remaining.popleft()
            if not remaining:
                del self._remainder[node]
            if self.reuse(scope, nodeid):
                continue
            assigned.setdefault(scope, {})[nodeid] = False
            indices.append(self.item_index(node, nodeid))
            slots -= 1
        if indices:
            node.send_runtest_some(indices)
        self.plan_ahead()
        if (
            not self._priming_workers
            and node not in self._remainder
            and not self.has_group_for(node)
        ):
            # A shutdown marker supplies lookahead for the worker's final item.
            node.shutdown()

    def mark_test_complete(
        self, node: WorkerController, item_index: int, duration: float = 0
    ) -> None:
        nodeid = self.registered_collections[node][item_index]
        scope = self._split_scope(nodeid)
        assigned = self.assigned_work[node][scope]
        del assigned[nodeid]
        if not assigned:
            del self.assigned_work[node][scope]
        self._reschedule(node)

    def remove_node(self, node: WorkerController) -> str | None:
        return self._requeue_node(node, retry_crash=True)

    def _requeue_node(
        self, node: WorkerController, *, retry_crash: bool = True
    ) -> str | None:
        assigned = self.assigned_work.pop(node)
        crashitem = next(
            (nodeid for group in assigned.values() for nodeid in group), None
        )
        retry = {scope: deque(group) for scope, group in assigned.items()}
        if crashitem is not None and not retry_crash:
            _ = retry[self._split_scope(crashitem)].popleft()
        if remainder := self._remainder.pop(node, None):
            scope, pending = remainder
            retry.setdefault(scope, deque()).extend(pending)
        self._unassigned.extend(
            (scope, cases) for scope, cases in retry.items() if cases
        )
        for worker in self.nodes:
            self._reschedule(worker)
        return crashitem


class ProofLoadFileScheduling(IncrementalLoadFileScheduling):
    def __init__(self, config: Config, log: Producer, events: "ProofEvents") -> None:
        super().__init__(config, log)
        self.events = events

    def prepare_groups(self, groups: dict[str, deque[str]]) -> None:
        assert self.collection is not None
        self.events.bind_collection(self.collection)
        if self.config.option.loadscopereorder:
            self._plan_incrementally(groups)
        else:
            self.events.plan(self.collection)
        self._unassigned.extend(self._order_file_groups(groups))
        if self.events.joined:
            Thread(target=self.events.watch_joined, daemon=True).start()

    def reuse(self, scope: str, nodeid: str) -> bool:
        if self.events.reuse_before_dispatch(nodeid):
            return True
        self.events.dispatched_files.add(scope)
        return False

    def _plan_incrementally(self, groups: dict[str, deque[str]]) -> None:
        waiting = {
            scope: sum(case in self.events.manifests for case in cases)
            for scope, cases in groups.items()
        }

        def start_after_batch(names: list[str]) -> None:
            ready = {}
            for name in names:
                scope = self._split_scope(name)
                waiting[scope] -= 1
                if waiting[scope] == 0:
                    cases = groups[scope]
                    if self.events.published or not self._awaiting_proofs(cases):
                        ready[scope] = groups.pop(scope)
            self._start_ready_files(ready)

        self.events.plan(
            self.collection,
            before_lookup=lambda: self._start_ready_files(
                {
                    scope: groups.pop(scope)
                    for scope, count in waiting.items()
                    if not count
                }
            ),
            after_lookup=start_after_batch,
        )

    def _start_ready_files(self, ready: dict[str, deque[str]]) -> None:
        if not ready:
            return
        self._unassigned.extend(self._order_file_groups(ready))
        self._priming_workers = True
        try:
            for worker in sorted(
                self.nodes, key=lambda node: self._pending_of(self.assigned_work[node])
            ):
                self._reschedule(worker)
        finally:
            self._priming_workers = False

    def _awaiting_proofs(self, cases: deque[str]) -> bool:
        return all(
            node in self.events.joined or node in self.events.available
            for node in cases
        )

    def _order_file_groups(
        self, groups: dict[str, deque[str]]
    ) -> list[tuple[str, deque[str]]]:
        def priority(
            group: tuple[str, deque[str]],
        ) -> tuple[bool, int, bool, int, bytes]:
            scope, cases = group
            awaiting_proofs = self._awaiting_proofs(cases)
            if not self.config.option.loadscopereorder:
                return awaiting_proofs, 0, False, 0, b""
            count = len(cases)
            managed = all(node in self.events.requested for node in cases)
            if managed:
                # A fresh per-run order spreads duplicate work among similarly sized files.
                order = sha256(f"{self.events.owner}:{scope}".encode()).digest()
                return awaiting_proofs, -count.bit_length(), True, 0, order
            return awaiting_proofs, -count.bit_length(), False, -count, b""

        return sorted(groups.items(), key=priority)


@final
class LiveLoadFileScheduling(IncrementalLoadFileScheduling):
    def __init__(self, config: Config, log: Producer, results: "LiveResults") -> None:
        super().__init__(config, log)
        self.results = results
        plugin = config.pluginmanager.get_plugin(SHARED_COLLECTION)
        self.shared = plugin if isinstance(plugin, SharedCollection) else None
        self.slot_collections: dict[int, list[str]] = {}
        self.group_slots: dict[str, int] = {}
        self.local_indexes: dict[WorkerController, dict[str, int]] = {}
        self.collection_drift = False

    @property
    @override
    def collection_is_completed(self) -> bool:
        if self.shared is not None:
            return len(self.slot_collections) == self.numnodes
        return super().collection_is_completed

    @override
    def add_node_collection(
        self,
        node: WorkerController,
        collection: Sequence[str],
        group_names: Sequence[str | None] | None = None,
    ) -> None:
        if self.shared is None:
            super().add_node_collection(node, collection)
            return
        slot = self.shared.slot(node)
        names = list(collection)
        previous = self.slot_collections.setdefault(slot, names)
        if previous != names:
            self._reject_collection(
                f"Replacement changed the collection for worker slot {slot}"
            )
            return
        for name in names:
            file = self._split_scope(name)
            if self.group_slots.setdefault(file, slot) != slot:
                self._reject_collection(f"Multiple workers collected {file}")
                return
        self.registered_collections[node] = names
        self.local_indexes[node] = {name: index for index, name in enumerate(names)}
        if self.collection is None:
            # Start looking up late results while the remaining workers collect.
            self.results.watch(
                list(
                    islice(
                        chain.from_iterable(self.slot_collections.values()), LOOKUP_SIZE
                    )
                )
            )

    def _reject_collection(self, message: str) -> None:
        from pytest import CollectReport

        self.collection_drift = True
        self.config.hook.pytest_collectreport(
            report=CollectReport(
                nodeid="Testmon shared collection",
                outcome="failed",
                longrepr=message,
                result=[],
            )
        )

    @override
    def schedule(self) -> None:
        if self.shared is None:
            super().schedule()
            return
        if self.collection_drift or (
            self.shared.failed and not self.shared.continue_after_collection_error
        ):
            self.collection = []
            for node in self.nodes:
                node.shutdown()
            return
        if self.collection is None:
            self.collection = list(chain.from_iterable(self.slot_collections.values()))
            if len(self.collection) != len(set(self.collection)):
                self._reject_collection("Multiple workers collected the same test")
                self.collection = []
                for node in self.nodes:
                    node.shutdown()
                return
            groups: dict[str, deque[str]] = {}
            for name in self.collection:
                groups.setdefault(self._split_scope(name), deque()).append(name)
            self.shared.remember_runnable(self.collection)
            self.prepare_groups(groups)
            terminal = self.config.pluginmanager.get_plugin("terminalreporter")
            if isinstance(terminal, TerminalReporter) and terminal.verbosity >= 0:
                terminal.write_line(
                    f"Testmon: {len(self.collection)} tests collected across {self.numnodes} workers"
                )
        assert self.shared.session is not None
        self.shared.session.testscollected = len(self.collection)
        for node in self.nodes:
            self._reschedule(node)

    @override
    def item_index(self, node: WorkerController, nodeid: str, /) -> int:
        if self.shared is not None:
            return self.local_indexes[node][nodeid]
        return super().item_index(node, nodeid)

    def can_run(self, node: WorkerController, scope: str) -> bool:
        return self.shared is None or self.group_slots[scope] == self.shared.slot(node)

    @override
    def has_group_for(self, node: WorkerController, /) -> bool:
        return any(self.can_run(node, scope) for scope, _ in self._unassigned)

    @override
    def remove_node(self, node: WorkerController) -> str | None:
        if self.shared is not None:
            _ = self.local_indexes.pop(node, None)
            _ = self.registered_collections.pop(node, None)
        return self._requeue_node(node, retry_crash=self.shared is None)

    def prepare_groups(self, groups: dict[str, deque[str]]) -> None:
        work = groups.items()
        if self.config.option.loadscopereorder:
            work = sorted(
                work,
                key=lambda entry: (
                    -len(entry[1]),
                    sha256(f"{self.results.execution}:{entry[0]}".encode()).digest(),
                ),
            )
        self._unassigned.extend(work)
        self.plan_ahead()

    def take_group(
        self, node: WorkerController | None = None
    ) -> tuple[str, deque[str]] | None:
        busy = self.results.busy_scopes()
        first = None
        for index, group in enumerate(self._unassigned):
            scope, _ = group
            if node is not None and not self.can_run(node, scope):
                continue
            if first is None:
                first = index
            if scope not in busy:
                first = index
                break
        if first is None:
            return None
        group = self._unassigned[first]
        del self._unassigned[first]
        return group

    def plan_ahead(self) -> None:
        remainders = (cases for _, cases in self._remainder.values())
        candidates = list(
            islice(
                chain.from_iterable(cases for _, cases in self._unassigned), LOOKUP_SIZE
            )
        )
        names = islice(chain(chain.from_iterable(remainders), candidates), LOOKUP_SIZE)
        active = (
            nodeid
            for assigned in self.assigned_work.values()
            for group in assigned.values()
            for nodeid in group
        )
        self.results.watch(list(names), active=active, candidates=candidates)

    def reuse(self, scope: str, nodeid: str) -> bool:
        return self.results.reuse(nodeid)
