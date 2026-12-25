"""Incremental dispatch for the proof-aware xdist loadfile scheduler."""

from collections import deque
from threading import Thread
from typing import TYPE_CHECKING

from pytest import Config
from xdist.remote import Producer
from xdist.scheduler.loadfile import LoadFileScheduling
from xdist.workermanage import WorkerController

if TYPE_CHECKING:
    from testmon.proof_events import ProofEvents


class ProofLoadFileScheduling(LoadFileScheduling):
    # xdist reads the next index before it starts the current test.
    LOOKAHEAD = 2

    def __init__(self, config: Config, log: Producer, events: "ProofEvents") -> None:
        super().__init__(config, log)
        self.events = events
        self._unassigned: deque[tuple[str, deque[str]]] = deque()
        self._remainder: dict[WorkerController, tuple[str, deque[str]]] = {}
        self._indices: dict[str, int] = {}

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
            self.events.plan(self.collection)
            self._indices = {
                nodeid: index for index, nodeid in enumerate(self.collection)
            }
            groups: dict[str, deque[str]] = {}
            for nodeid in self.collection:
                groups.setdefault(self._split_scope(nodeid), deque()).append(nodeid)
            ordered = sorted(
                groups.items(),
                key=lambda group: (
                    all(
                        node in self.events.joined or node in self.events.available
                        for node in group[1]
                    ),
                    -len(group[1]) if self.config.option.loadscopereorder else 0,
                ),
            )
            self._unassigned.extend(ordered)
            if self.events.joined:
                Thread(target=self.events.watch_joined, daemon=True).start()
        for node in self.nodes:
            self._reschedule(node)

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
                self._remainder[node] = self._unassigned.popleft()
            scope, remaining = self._remainder[node]
            nodeid = remaining.popleft()
            if not remaining:
                del self._remainder[node]
            if self.events.reuse_before_dispatch(nodeid):
                continue
            assigned.setdefault(scope, {})[nodeid] = False
            indices.append(self._indices[nodeid])
            slots -= 1
        if indices:
            node.send_runtest_some(indices)
        if node not in self._remainder and not self._unassigned:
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
