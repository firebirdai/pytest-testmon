"""A holder, a piece holder for each file and a child for each call.

The holder has the session set-ups, a piece holder the import and the file-level ones.
A process that ran a call never runs another.
"""

import os
import pickle
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import BinaryIO, Generic, TypeVar

from testtorrent.observe import Observing
from testtorrent.questions import Names, OfTest, discovery, for_test, goals
from testtorrent.sides import HoldingSide, PytestSide, Ran
from testtorrent.types import Answer, Consumption, Land, Outcome, Started

Announce = Callable[[Sequence[str]], list[Started]]


T = TypeVar("T")


@dataclass(frozen=True)
class _Order:
    file: str
    wanted: frozenset[str]


@dataclass(frozen=True)
class _Shown:
    ran: Ran


@dataclass(frozen=True)
class _Done:
    """One order is over; `code` is how its piece holder exited."""

    code: int


_Message = Answer | _Shown | _Done


@dataclass(frozen=True)
class _Holder:
    pid: int
    orders: BinaryIO
    replies: BinaryIO


class Answerer:
    """Holds its collaborators, what was consumed before any piece and one holder: constant."""

    def __init__(
        self,
        pytest: PytestSide,
        observer: Observing,
        name: Names,
        announce: Announce,
        inherited: Consumption,
    ) -> None:
        self._pytest = pytest
        self._observer = observer
        self._name = name
        self._announce = announce
        self._inherited = inherited
        self._holder: _Holder | None = None

    def piece(self, file: str, started: Sequence[Started], land: Land) -> None:
        """Have the holder fork this file's piece holder and land each answer as it arrives."""
        wanted = {s.question: s for s in started}
        holder = self._holder = self._holder or self._fork_holder()
        _send(holder.orders, _Order(file, frozenset(wanted)))
        code = None
        for message in _Stream[_Message](holder.replies):
            if isinstance(message, _Done):
                code = message.code
                break
            self._take(message, wanted, land)
        what = "the piece holder"
        if code is None:
            what, code = "the holder", self._reap(holder)
        if code:
            # Whatever never landed was not answered: say so, never pass.
            for question in list(wanted):
                self._take(_died(question, what, code), wanted, land)

    def close(self, land: Land) -> None:
        """The holder cleans up its session set-ups and exits."""
        holder = self._holder
        if holder is None:
            return
        holder.orders.close()
        for message in _Stream[_Message](holder.replies):
            self._take(message, {}, land)
        code = self._reap(holder)
        if code:
            raise RuntimeError(f"the holder exited {code} while cleaning up")

    def _fork_holder(self) -> _Holder:
        orders, ordering = os.pipe()
        replies, replying = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(ordering)
            os.close(replies)
            self._serve(os.fdopen(orders, "rb"), os.fdopen(replying, "wb"))
        os.close(orders)
        os.close(replying)
        return _Holder(pid, os.fdopen(ordering, "wb"), os.fdopen(replies, "rb"))

    def _reap(self, holder: _Holder) -> int:
        self._holder = None
        holder.orders.close()
        holder.replies.close()
        _, status = os.waitpid(holder.pid, 0)
        return os.waitstatus_to_exitcode(status)

    def _take(self, message: _Message, wanted: dict[str, Started], land: Land) -> None:
        if isinstance(message, _Shown):
            self._pytest.show(message.ran)
            return
        if isinstance(message, _Done):
            return
        started = wanted.pop(message.question, None)
        if started is None:
            # Only a clean-up arrives unstarted: its call ran here.
            if not message.covers:
                return
            started = self._announce([message.question])[0]
        land(message, started)

    def _serve(self, orders: BinaryIO, out: BinaryIO) -> None:
        """The holder: imports no test file; holds what session set-ups its calls require."""
        status = 1
        try:
            held = self._inherited
            have: set[str] = set()
            for order in _Stream[_Order](orders):
                code, needed = self._fork_piece(order, held, frozenset(have), out)
                while needed and not code and isinstance(self._pytest, HoldingSide):
                    watching = self._observer.watch(held)
                    self._pytest.hold(needed)
                    held = watching.close()
                    have.update(needed)
                    code, needed = self._fork_piece(order, held, frozenset(have), out)
                _send(out, _Done(code))
            if have and isinstance(self._pytest, HoldingSide):
                _send(out, _Shown(self._pytest.release()))
            status = 0
        finally:
            os._exit(status)

    def _fork_piece(
        self, order: _Order, held: Consumption, have: frozenset[str], out: BinaryIO
    ) -> tuple[int, tuple[str, ...]]:
        """How the piece holder exited, and the session set-ups it needs held first."""
        with tempfile.TemporaryFile() as needs:
            child = os.fork()
            if child == 0:
                status = 1
                try:
                    needed = self._hold_piece(order, held, have, out)
                    pickle.dump(needed, needs)
                    needs.flush()
                    status = 0
                finally:
                    os._exit(status)
            _, status = os.waitpid(child, 0)
            code = os.waitstatus_to_exitcode(status)
            needs.seek(0)
            needed = () if code else pickle.load(needs)  # from its own forked child
        return code, needed

    def _hold_piece(
        self, order: _Order, held: Consumption, have: frozenset[str], out: BinaryIO
    ) -> tuple[str, ...]:
        """The piece holder: import and collect once, watched, then one child per call.

        Returns session set-ups the holder lacks, having answered nothing.
        """
        watching = self._observer.watch(held)
        collected = self._pytest.collect(order.file)
        consumption = watching.close()
        asked = discovery(self._name, order.file)
        found = [for_test(self._name, order.file, test) for test in collected.tests]
        calls: list[tuple[str, OfTest]] = [
            (test, questions)
            for test, questions in zip(collected.tests, found, strict=True)
            if order.wanted.intersection((questions.setup.id, questions.call.id))
        ]
        tests = tuple(test for test, _ in calls)
        side = self._pytest if isinstance(self._pytest, HoldingSide) else None
        if side and tests:
            needed = tuple(s for s in side.session_setups(tests) if s not in have)
            if needed:
                return needed
        if asked.id in order.wanted:
            if collected.failure is None:
                outputs = {"goals": goals(self._name, found)}
                _send(out, Answer(asked.id, "pass", consumption, outputs))
            else:
                failure = collected.failure
                _send(out, Answer(asked.id, "fail", consumption, report=failure))
        if side and tests:
            watching = self._observer.watch(consumption)
            side.hold_file(tests)
            consumption = watching.close()
        for test, questions in calls:
            ids = (questions.setup.id, questions.call.id, questions.cleanup.id)
            self._call(test, ids, order.wanted, consumption, out)
        if side and tests:
            _send(out, _Shown(side.release_file()))
        return ()

    def _call(
        self,
        test: str,
        ids: tuple[str, str, str],
        wanted: frozenset[str],
        inherited: Consumption,
        out: BinaryIO,
    ) -> None:
        """One child runs one test and exits."""
        with tempfile.TemporaryFile() as left:
            child = os.fork()
            if child == 0:
                status = 1
                try:
                    watching = self._observer.watch(inherited)
                    ran = self._pytest.run(test)
                    pickle.dump((ran, watching.close()), left)
                    left.flush()
                    status = 0
                finally:
                    os._exit(status)
            _, status = os.waitpid(child, 0)
            code = os.waitstatus_to_exitcode(status)
            left.seek(0)
            data = left.read()
        if code or not data:
            for question in ids[:2]:
                if question in wanted:
                    _send(out, _died(question, "the call's process", code))
            return
        ran, consumption = pickle.loads(data)  # from its own forked child
        if ids[1] in wanted:
            _send(out, _Shown(ran))
        for answer in _answers(ran, ids, consumption):
            if answer.question in wanted or answer.covers:
                _send(out, answer)


def _answers(
    ran: Ran, ids: tuple[str, str, str], consumption: Consumption
) -> list[Answer]:
    """An answer for each phase that ran; a test that did not run gets no call answer."""
    setup, call, cleanup = ids
    phases = {phase.when: phase for phase in ran.phases}

    def answer(question: str, when: str, covers: dict[str, str]) -> Answer:
        phase = phases[when]
        outcome: Outcome = "fail" if phase.outcome == "failed" else "pass"
        seen = consumption
        if phase.outcome == "skipped":
            seen = Consumption(not_shared="skipped")
        return Answer(question, outcome, seen, report=phase.report, covers=covers)

    answers: list[Answer] = []
    if "setup" in phases:
        answers.append(answer(setup, "setup", {}))
    if "call" in phases and phases["call"].outcome != "skipped":
        answers.append(answer(call, "call", {}))
        if "teardown" in phases:
            answers.append(answer(cleanup, "teardown", {call: ""}))
    return answers


def _died(question: str, what: str, code: int) -> Answer:
    reason = f"{what} exited {code} before answering"
    return Answer(question, "fail", Consumption(not_shared=reason), report=reason)


def _send(out: BinaryIO, message: object) -> None:
    pickle.dump(message, out)
    out.flush()


class _Stream(Generic[T]):
    """What the other end sent, until it closes the pipe."""

    def __init__(self, messages: BinaryIO) -> None:
        self._messages = messages

    def __iter__(self) -> "_Stream[T]":
        return self

    def __next__(self) -> T:
        try:
            message: T = pickle.load(self._messages)  # from the process it forked or was forked by
        except (EOFError, pickle.UnpicklingError):
            raise StopIteration from None
        return message
