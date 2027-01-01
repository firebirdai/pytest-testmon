"""--testtorrent-peers N: start N peers, and take work until none is left.

From README.md, "TestTorrent":

> Every worker in every pull request is a peer: it publishes each answer the moment it has one and drops work the moment a peer answers it.

From graph.md, "Principles":

> **Workers are disposable.** A worker pulls a bounded piece of work, answers it, publishes and forgets.

From graph.md, "Fixtures":

> **A call with no result is run again** under the fixture, even when the call itself is answered.

A peer is a fork of the collected process with a run of its own. The process that forked it hands it one test
at a time, as pytest-xdist's controller does, and reports what comes back.
"""

import os
import random
import sys
from collections import deque
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from multiprocessing import Pipe
from multiprocessing.connection import Connection, wait

import pytest
from _pytest.runner import CallInfo

from testtorrent.run import fixtures
from testtorrent.run.shared import Shared, Tally, earlier, say_failure
from testtorrent.swarm.feed import Watch
from testtorrent.swarm.session import ApiException, HTTPError

# A test that has taken this many peers down with it is reported, not handed out again.
_DEATHS = 2


@dataclass(frozen=True)
class Options:
    """What the plugin read from the command line and the environment."""

    peers: int
    again: bool
    why: str | None
    url: str | None
    api_key: str | None
    keep: str | None


@dataclass(frozen=True)
class Step:
    """One test of the run: to be executed, or to be reported as it was answered."""

    item: pytest.Item
    execute: bool
    following: pytest.Item | None = None
    failure: str | None = None


def count(options: Options) -> int:
    """Give the number of peers the first line states."""
    return max(1, options.peers) if hasattr(os, "fork") else 1


def schedule(
    shared: Shared | None,
    options: Options,
    items: Sequence[pytest.Item],
    to_run: frozenset[str],
    failed: Mapping[str, str],
    reports: list[pytest.TestReport],
) -> Iterator[Step]:
    """Give each test of the run its turn: execute what is left, report the rest."""
    # `reports` holds the reports of the test just executed, for a peer to send back.
    if shared is None or not shared.opened:
        yield from _Turns(None, None, items, to_run, failed).all()
    elif count(options) > 1 and len(to_run) > 1:
        yield from _swarm(shared, options, items, to_run, failed, reports)
    else:
        watch = _watch(shared, options) if to_run else None
        try:
            yield from _Turns(shared, watch, items, to_run, failed).all()
        finally:
            if watch is not None:
                watch.stop()


def _watch(shared: Shared, options: Options) -> Watch | None:
    """Follow the peers, unless everything is to run again whatever they answer."""
    if options.again:
        return None
    try:
        return Watch(shared.session, shared.page())
    except (ApiException, HTTPError):
        return None


def _done(watch: Watch, item: pytest.Item) -> bool:
    """Say whether peers have answered a test: neither its call nor the test is left."""
    asked = fixtures.asked(item)
    return watch.answered(asked.call.id, asked.test.id)


def _elsewhere(queue: deque) -> None:
    """Go on in an order of its own: a peer is taking the same work in the same order."""
    # BitTorrent's random piece: two peers that walk one list in step would do all of it twice.
    order = random.sample(list(queue), len(queue))
    queue.clear()
    queue.extend(order)


@dataclass
class _Teardown:
    """What pytest still has set up, when the test it kept it for is not the next one run."""
    # Pytest is told which test follows the one it runs. A peer can answer that test first.

    item: pytest.Item | None = None
    following: pytest.Item | None = None

    def before(self, item: pytest.Item | None) -> None:
        """Finalise what the test now next does not share, as pytest would have."""
        last, expected = self.item, self.following
        if last is None or expected is None or expected is item:
            return
        self.following = item
        # Pytest has no public call for this; it is what its own teardown hook does.
        call = CallInfo.from_call(lambda: last.session._setupstate.teardown_exact(item), when="teardown")
        if call.excinfo is not None:
            last.ihook.pytest_runtest_logreport(report=last.ihook.pytest_runtest_makereport(item=last, call=call))

    def ran(self, item: pytest.Item, following: pytest.Item | None) -> None:
        """Remember the test just run and the one pytest was told follows it."""
        self.item, self.following = item, following


class _Turns:
    """The turns of one process: in collection order, work a peer has started last."""

    def __init__(
        self,
        shared: Shared | None,
        watch: Watch | None,
        items: Sequence[pytest.Item],
        to_run: frozenset[str],
        failed: Mapping[str, str],
    ) -> None:
        """Queue every test of the run."""
        self.shared, self.watch, self.to_run, self.failed = shared, watch, to_run, failed
        self.queue = deque(items)
        self.postponed: set[str] = set()

    def all(self) -> Iterator[Step]:
        """Give each test its turn."""
        kept = _Teardown()
        while self.queue:
            item = self.queue.popleft()
            if item.nodeid not in self.to_run:
                yield Step(item, False, failure=self.failed.get(item.nodeid))
            elif self._answered(item):
                yield self._dropped(item)
            elif self._postpone(item):
                self.queue.append(item)
            else:
                following = self._following()
                kept.before(item)
                if self.shared is not None:
                    self.shared.starting(item)
                yield Step(item, True, following)
                kept.ran(item, following)
                if self.watch is not None and self.watch.raced(fixtures.asked(item).call.id):
                    _elsewhere(self.queue)
        kept.before(None)

    def _answered(self, item: pytest.Item) -> bool:
        """Say whether a peer has answered a test this run has not started."""
        return self.watch is not None and _done(self.watch, item)

    def _dropped(self, item: pytest.Item) -> Step:
        """Report a peer's answer in place of running the test."""
        failure = self.shared.failure(item, self.watch.listed())
        if failure is not None:
            self.shared.reported(item.nodeid, failure)
            say_failure(item, failure)
        return Step(item, False, failure=failure)

    def _busy(self, item: pytest.Item) -> bool:
        """Say whether a peer is working on a test."""
        return self.watch is not None and self.watch.started(fixtures.asked(item).call.id)

    def _postpone(self, item: pytest.Item) -> bool:
        """Put a test a peer has started behind the others, once: nobody waits for it."""
        if item.nodeid in self.postponed or not self._busy(item):
            return False
        if not any(other.nodeid in self.to_run for other in self.queue):
            return False
        self.postponed.add(item.nodeid)
        return True

    def _following(self) -> pytest.Item | None:
        """Guess the test run after this one."""
        waiting = [other for other in self.queue if other.nodeid in self.to_run and not self._answered(other)]
        free = (other for other in waiting if other.nodeid in self.postponed or not self._busy(other))
        return next(free, waiting[0] if waiting else None)


@dataclass
class _Member:
    """One peer as the process that forked it sees it."""

    pid: int
    pipe: Connection
    tally: Tally | None = None
    taken: list[int] = field(default_factory=list)
    dismissed: bool = False


def _swarm(
    shared: Shared,
    options: Options,
    items: Sequence[pytest.Item],
    to_run: frozenset[str],
    failed: Mapping[str, str],
    reports: list[pytest.TestReport],
) -> Iterator[Step]:
    """Report what is answered, then fork peers and hand them the rest until none is left."""
    for item in items:
        if item.nodeid not in to_run:
            yield Step(item, False, failure=failed.get(item.nodeid))
    session = items[0].session
    queue = deque(index for index, item in enumerate(items) if item.nodeid in to_run)
    members: dict[Connection, _Member] = {}
    deaths: dict[int, int] = {}
    size = count(options)
    try:
        while queue or members:
            taking = sum(not member.dismissed for member in members.values())
            for _ in range(min(size, len(queue)) - taking):
                ours, theirs = Pipe()
                for stream in (sys.stdout, sys.stderr):
                    stream.flush()
                pid = os.fork()
                if pid == 0:
                    ours.close()
                    for other in members:
                        other.close()
                    try:
                        yield from _peer(shared, options, session, items, theirs, reports)
                    finally:
                        # A peer never goes on to end the session it was forked from.
                        os._exit(0)
                theirs.close()
                members[ours] = _Member(pid, ours)
            for ready in wait(list(members)):
                member = members[ready]
                try:
                    message = member.pipe.recv()
                except (EOFError, OSError):
                    del members[ready]
                    _count(shared, member)
                    os.waitpid(member.pid, 0)
                    _requeue(member, queue, deaths, items)
                    continue
                _hear(member, message, shared, items, queue)
                if session.shouldfail or session.shouldstop:
                    return
    finally:
        for member in members.values():
            _count(shared, member)
            os.kill(member.pid, 9)
            os.waitpid(member.pid, 0)
        shared.forget()


def _hear(member: _Member, message: tuple, shared: Shared, items: Sequence[pytest.Item], queue: deque[int]) -> None:
    """Answer one message of one peer."""
    kind = message[0]
    if kind == "want":
        index = queue.popleft() if queue else None
        if index is None:
            member.dismissed = True
        else:
            member.taken.append(index)
        member.pipe.send(index)
        return
    if kind == "done":
        member.tally = message[1]
        return
    if kind == "raced":
        _elsewhere(queue)
        return
    member.taken.remove(message[1])
    item = items[message[1]]
    if kind == "later":
        queue.append(message[1])
    elif kind == "answered":
        shared.reported(item.nodeid, message[2])
        earlier(item, message[2])
        if message[2] is not None:
            say_failure(item, message[2])
    elif kind == "ran":
        member.tally = message[3]
        config = item.config
        item.ihook.pytest_runtest_logstart(nodeid=item.nodeid, location=item.location)
        for data in message[2]:
            report = config.hook.pytest_report_from_serializable(config=config, data=data)
            if report.failed:
                shared.reported(item.nodeid, str(report.longrepr))
            item.ihook.pytest_runtest_logreport(report=report)
        item.ihook.pytest_runtest_logfinish(nodeid=item.nodeid, location=item.location)


def _count(shared: Shared, member: _Member) -> None:
    """Add what a peer last said it had done to the run's numbers, once."""
    if member.tally is not None:
        shared.absorb(member.tally)
        member.tally = None


def _requeue(member: _Member, queue: deque[int], deaths: dict[int, int], items: Sequence[pytest.Item]) -> None:
    """Give a dead peer's work to the others."""
    if not member.taken:
        return
    running = member.taken[0]
    deaths[running] = deaths.get(running, 0) + 1
    if deaths[running] >= _DEATHS:
        member.taken.pop(0)
        item = items[running]
        report = pytest.TestReport(
            nodeid=item.nodeid,
            location=item.location,
            keywords=dict.fromkeys(item.keywords, 1),
            outcome="failed",
            longrepr=f"{_DEATHS} peers died while running this test",
            when="call",
        )
        item.ihook.pytest_runtest_logreport(report=report)
    queue.extendleft(reversed(member.taken))


def _peer(
    shared: Shared,
    options: Options,
    session: pytest.Session,
    items: Sequence[pytest.Item],
    pipe: Connection,
    reports: list[pytest.TestReport],
) -> Iterator[Step]:
    """In a forked process: take tests until there is none, and send back what each one reported."""
    config = session.config
    manager = config.pluginmanager
    # The forking process speaks to the person and counts the failures.
    terminal = manager.get_plugin("terminalreporter")
    if terminal is not None:
        manager.unregister(terminal)
    config.option.maxfail = 0
    capture = manager.getplugin("capturemanager")
    if capture is not None and capture.is_globally_capturing():
        capture.stop_global_capturing()
        capture.start_global_capturing()
    watch: Watch | None = None
    try:
        shared.join()
        watch = _watch(shared, options)
    except (ApiException, HTTPError):
        pass  # A peer the server does not take still runs tests.
    postponed: set[int] = set()

    def take() -> int | None:
        """Ask for the next test that no peer has answered or, for now, started."""
        while True:
            pipe.send(("want",))
            index = pipe.recv()
            if index is None or not drop(index):
                return index

    def drop(index: int) -> bool:
        """Give back a test that need not be run now."""
        if watch is None:
            return False
        asked = fixtures.asked(items[index])
        if watch.answered(asked.call.id, asked.test.id):
            pipe.send(("answered", index, shared.failure(items[index], watch.listed())))
        elif index not in postponed and watch.started(asked.call.id):
            postponed.add(index)
            pipe.send(("later", index))
        else:
            return False
        return True

    kept = _Teardown()
    current = take()
    while current is not None:
        following = take()
        item = items[current]
        after = None if following is None else items[following]
        # A peer may have answered it while the test before it ran.
        if not (watch is not None and _done(watch, item) and drop(current)):
            kept.before(item)
            shared.starting(item)
            yield Step(item, True, after)
            kept.ran(item, after)
            data = [config.hook.pytest_report_to_serializable(config=config, report=r) for r in reports]
            pipe.send(("ran", current, data, shared.tally()))
            if watch is not None and watch.raced(fixtures.asked(item).call.id):
                pipe.send(("raced",))
        current = following
    kept.before(None)
    if watch is not None:
        watch.stop()
    try:
        shared.session.cancel()
    except (ApiException, HTTPError):
        pass
    pipe.send(("done", shared.tally()))
    pipe.close()
