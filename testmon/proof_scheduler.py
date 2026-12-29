"""Incremental dispatch for the proof-aware xdist loadfile scheduler."""

from collections import deque
from hashlib import sha256
from itertools import chain, islice
from threading import Thread
from typing import TYPE_CHECKING

from pytest import Config
from xdist.remote import Producer
from xdist.scheduler.loadfile import LoadFileScheduling
from xdist.workermanage import WorkerController

from testmon.live_results import LOOKUP_SIZE

if TYPE_CHECKING:
    from testmon.live_results import LiveResults
    from testmon.proof_events import ProofEvents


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

    def take_group(self) -> tuple[str, deque[str]]:
        return self._unassigned.popleft()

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
                self._remainder[node] = self.take_group()
            scope, remaining = self._remainder[node]
            nodeid = remaining.popleft()
            if not remaining:
                del self._remainder[node]
            if self.reuse(scope, nodeid):
                continue
            assigned.setdefault(scope, {})[nodeid] = False
            indices.append(self._indices[nodeid])
            slots -= 1
        if indices:
            node.send_runtest_some(indices)
        self.plan_ahead()
        if (
            not self._priming_workers
            and node not in self._remainder
            and not self._unassigned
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
        assigned = self.assigned_work.pop(node)
        crashitem = next(
            (nodeid for group in assigned.values() for nodeid in group), None
        )
        retry = {scope: deque(group) for scope, group in assigned.items()}
        if remainder := self._remainder.pop(node, None):
            scope, pending = remainder
            retry.setdefault(scope, deque()).extend(pending)
        self._unassigned.extend(retry.items())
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


class LiveLoadFileScheduling(IncrementalLoadFileScheduling):
    def __init__(self, config: Config, log: Producer, results: "LiveResults") -> None:
        super().__init__(config, log)
        self.results = results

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

    def take_group(self) -> tuple[str, deque[str]]:
        busy = self.results.busy_scopes()
        if busy:
            for index, group in enumerate(self._unassigned):
                if group[0] not in busy:
                    del self._unassigned[index]
                    return group
        return super().take_group()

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
