"""Run the selected tests on whichever xdist worker is free.

Every worker collects the same tests, so any worker can run any of them. The
controller holds the queue; a worker holds only the test it is running and the
next one, which pytest needs before it can start the first. A thread leases tests
ahead of the workers, and a test that someone else answers is dropped from the
controller's queue. One already on a worker runs, and its result repeats the other.

Under --dist loadfile, loadscope and loadgroup the unit is xdist's own: a worker
is given a whole file, scope or group, fed from here one test at a time, and no
unit is ever split between workers.
https://pytest-xdist.readthedocs.io/en/stable/distribution.html

A worker does not wait for a lease once leases have only ever granted: it runs
tests whose lease is still on its way, and their results are held until it
arrives. At most AHEAD tests can be waiting for a receipt. The first answered
receipt ends this, because from then on waiting can save running a test.
"""

from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from random import Random
from testmon.run_api import ATTEMPT_ITEMS
from xdist.scheduler.loadfile import LoadFileScheduling
from xdist.scheduler.loadgroup import LoadGroupScheduling
from xdist.scheduler.loadscope import LoadScopeScheduling
from xdist.scheduler.worksteal import MIN_PENDING, WorkStealingScheduling


# Tests leased by one request (three attempts each).
WINDOW = ATTEMPT_ITEMS // 3


# The most tests leased and not yet handed to a worker. A lease tells every other
# run that the test is taken, so a run takes no more than its workers can hold.
HORIZON = 512


# The most tests whose receipt is outstanding, run or not. It bounds held results.
AHEAD = 16384


# How xdist names the unit that each mode keeps on one worker.
UNITS = {
    "loadfile": LoadFileScheduling,
    "loadscope": LoadScopeScheduling,
    "loadgroup": LoadGroupScheduling,
}


@dataclass
class _Lease:
    window: list[int]
    cases: list[str]
    receipts: Future[list[str]]
    # How many, from the start of the window, were handed out before the receipts.
    ahead: int = 0


class GraphScheduler(WorkStealingScheduling):
    def __init__(
        self,
        config,
        log,
        *,
        workers: int,
        admit: Callable[[Sequence[str]], list[str]],
        answered: Callable[[str], bool],
        ran_ahead: Callable[[Sequence[str]], None],
        settled: Callable[[Sequence[str], Sequence[str]], None],
        exhausted: Callable[[], None],
        preferred: Callable[[Sequence[str], list[int]], int],
        seed: int,
        fall_back: Callable[[], bool],
        confirm: Callable[[], None],
    ):
        super().__init__(config, log)
        self.numnodes = workers
        self._admit = admit
        self._answered = answered
        self._ran_ahead = ran_ahead
        self._settled = settled
        self._granted = False
        self._reusing = False
        self._exhausted = exhausted
        self._preferred = preferred
        self.waiting: list[int] = []
        self._random = Random(seed)
        self._fall_back = fall_back
        self._confirm = confirm
        # Reused tests not sent to any worker, in case they have to run after all.
        self._left: list[int] = []
        # Dropped before any worker had them.
        self._dropped: set[int] = set()
        # The rest of each worker's unit, not yet sent to it.
        self._assigned: dict = {}
        self._units = UNITS.get(config.option.dist)
        self._largest_first = self._units is not None and config.option.loadscopereorder
        self._leases = ThreadPoolExecutor(1, thread_name_prefix="testmon-leases")
        self._leasing: deque[_Lease] = deque()

    def close(self) -> None:
        """Settle every lease before the run is completed or cancelled."""
        while self._leasing:
            self._receive()
        if not self.waiting and self.collection is not None:
            self._exhausted()
        self._leases.shutdown(wait=True, cancel_futures=True)

    @property
    def tests_finished(self) -> bool:
        return not self._unsent() and super().tests_finished

    @property
    def has_pending(self) -> bool:
        return self._unsent() or super().has_pending

    def _unsent(self) -> bool:
        """Whether a test may still be handed out. Receipts can outlast the workers."""
        return any(self._assigned.values()) or self._unleased()

    def _unleased(self) -> bool:
        return bool(self.waiting) or any(
            lease.ahead < len(lease.window) for lease in self._leasing
        )

    def schedule(self) -> None:
        if self.collection is None:
            if not self._check_nodes_have_same_collection():
                return
            self.collection = next(iter(self.node2collection.values()))
            self.waiting = self._order()
        self.check_schedule()

    def _unit(self, index: int) -> str:
        assert self.collection is not None and self._units is not None
        return self._units._split_scope(None, self.collection[index])

    def _order(self) -> list[int]:
        """Files in an order drawn from the seed, each file or unit kept together.

        Runs that start together then work on different files, so each can take
        the other's answers. Under a unit mode the largest units still go first,
        as in xdist.
        """
        assert self.collection is not None
        units: dict[str, list[int]] = {}
        for index, case in enumerate(self.collection):
            name = case.partition("::")[0] if self._units is None else self._unit(index)
            units.setdefault(name, []).append(index)
        found = list(units.values())
        self._random.shuffle(found)
        if self._largest_first:
            found.sort(key=len, reverse=True)
        return [index for unit in found for index in unit]

    def _whole(self, indices: list[int], count: int) -> int:
        """Extend a count so that it does not end inside a unit."""
        if self._units is None or not 0 < count < len(indices):
            return count
        last = self._unit(indices[count - 1])
        while count < len(indices) and self._unit(indices[count]) == last:
            count += 1
        return count

    def check_schedule(self) -> None:
        self._lease_ahead()
        while self._leasing and self._leasing[0].receipts.done():
            self._receive()
        up = [node for node in self.node2pending if not node.shutting_down]
        self._top_up(up)
        if self._left and not (self.pending or self._unsent()):
            self._confirm()
        if self._left and self._fall_back():
            self.pending.extend(sorted(self._left))
            self._left.clear()
            self._top_up(up)
        if not (self.waiting or self._leasing):
            self._exhausted()
        # With tests still to come, an empty hand is no reason to stop a worker.
        if not (self.pending or self._unleased()):
            # A worker holds its last test until told that no other will follow.
            for node in up:
                if not self._assigned.get(node):
                    if len(self.node2pending[node]) < MIN_PENDING:
                        node.shutdown()

    def remove_node(self, node):
        self.pending.extend(self._assigned.pop(node, ()))
        return super().remove_node(node)

    def _top_up(self, up: list) -> None:
        """Bring each worker back to its running test and the next one."""
        # One each in turn: a worker runs a test only once it knows the next.
        for _ in range(MIN_PENDING):
            for node in sorted(up, key=lambda node: len(self.node2pending[node])):
                if len(self.node2pending[node]) >= MIN_PENDING:
                    continue
                index = self._next_for(node)
                if index is not None:
                    self.node2pending[node].append(index)
                    node.send_runtest_some([index])

    def _next_for(self, node) -> int | None:
        assert self.collection is not None
        queue = self._assigned.setdefault(node, [])
        while True:
            while queue:
                index = queue.pop(0)
                if not self._answered(self.collection[index]):
                    return index
                self._drop(index)
            self._fill(lambda: 1, 1)
            if not self.pending:
                return None
            count = 1 if self._units is None else self._whole(self.pending, 1)
            queue.extend(self.pending[:count])
            del self.pending[:count]

    def _drop(self, index: int) -> None:
        self._left.append(index)
        self._dropped.add(index)
        self._reusing = True

    def _fill(self, room: Callable[[], int], needed: int) -> None:
        """Make leased tests available, without those answered since their lease."""
        assert self.collection is not None
        while True:
            # Only a short hand waits for the service, and not while it can run ahead.
            while self._leasing and len(self.pending) < max(1, needed):
                if self._granted and not self._reusing:
                    self._lease_ahead()
                    if self._run_ahead(room()):
                        continue
                    if not self.waiting:
                        break
                self._receive()
                self._lease_ahead()
            kept = []
            for index in self.pending:
                if self._answered(self.collection[index]):
                    self._drop(index)
                else:
                    kept.append(index)
            dropped = len(self.pending) - len(kept)
            self.pending[:] = kept
            if len(self.pending) >= max(1, needed) or not (dropped and self._leasing):
                return

    def _run_ahead(self, room: int) -> bool:
        assert self.collection is not None
        taken: list[int] = []
        for lease in self._leasing:
            left = lease.window[lease.ahead :]
            share = left[: self._whole(left, min(room - len(taken), len(left)))]
            lease.ahead += len(share)
            taken += share
        self._ran_ahead([self.collection[index] for index in taken])
        self.pending.extend(taken)
        return bool(taken)

    def _receive(self) -> None:
        lease = self._leasing.popleft()
        wanted = set(lease.receipts.result())
        self._granted = True
        self._reusing |= len(wanted) < len(lease.cases)
        early, unsent = [], []
        for position, (index, case) in enumerate(
            zip(lease.window, lease.cases, strict=True)
        ):
            if position < lease.ahead:
                (unsent if index in self._dropped else early).append(case)
            elif case in wanted:
                self.pending.append(index)
            else:
                self._left.append(index)
        self._settled(early, unsent)

    def _lease_ahead(self) -> None:
        assert self.collection is not None
        outstanding = sum(len(lease.window) for lease in self._leasing)
        unsent = len(self.pending) + outstanding
        unsent -= sum(lease.ahead for lease in self._leasing)
        while self.waiting and unsent < HORIZON and outstanding < AHEAD:
            if offset := self._preferred(self.collection, self.waiting):
                while (
                    self._units is not None
                    and offset
                    and self._unit(self.waiting[offset - 1])
                    == self._unit(self.waiting[offset])
                ):
                    offset -= 1
                self.waiting[:] = self.waiting[offset:] + self.waiting[:offset]
            size = self._whole(self.waiting, min(WINDOW, len(self.waiting)))
            window = self.waiting[:size]
            del self.waiting[:size]
            cases = [self.collection[index] for index in window]
            future = self._leases.submit(self._admit, cases)
            self._leasing.append(_Lease(window, cases, future))
            unsent += len(window)
            outstanding += len(window)
