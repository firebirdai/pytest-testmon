"""A piece holder for each file and a child for each call; a process that ran a call never runs another."""

import os
import pickle
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import BinaryIO

from testtorrent.observe import Observing
from testtorrent.questions import Names, discovery, for_test, goals
from testtorrent.sides import PytestSide, Ran
from testtorrent.types import Answer, Consumption, Land, Outcome, Started

type Announce = Callable[[Sequence[str]], list[Started]]


@dataclass(frozen=True)
class _Shown:
    ran: Ran


type _Message = Answer | _Shown


class Answerer:
    """Holds its collaborators and what this process consumed before any piece: constant."""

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

    def piece(self, file: str, started: Sequence[Started], land: Land) -> None:
        """Fork this file's piece holder and land each answer as it arrives."""
        wanted = {s.question: s for s in started}
        read, sending = os.pipe()
        holder = os.fork()
        if holder == 0:
            os.close(read)
            self._hold(file, frozenset(wanted), os.fdopen(sending, "wb"))
        os.close(sending)
        try:
            with os.fdopen(read, "rb") as messages:
                for message in _Stream(messages):
                    self._take(message, wanted, land)
        finally:
            _, status = os.waitpid(holder, 0)
        code = os.waitstatus_to_exitcode(status)
        if code:
            # Whatever never landed was not answered: say so, never pass.
            for question in list(wanted):
                self._take(_died(question, "the piece holder", code), wanted, land)

    def close(self, land: Land) -> None:
        """Nothing is left set up: every child tears down its own call before it exits."""

    def _take(self, message: _Message, wanted: dict[str, Started], land: Land) -> None:
        if isinstance(message, _Shown):
            self._pytest.show(message.ran)
            return
        started = wanted.pop(message.question, None)
        if started is None:
            # Only a clean-up arrives unstarted: its call ran here.
            if not message.covers:
                return
            started = self._announce([message.question])[0]
        land(message, started)

    def _hold(self, file: str, wanted: frozenset[str], out: BinaryIO) -> None:
        """The piece holder: import and collect once, watched, then one child per call."""
        status = 1
        try:
            watching = self._observer.watch(self._inherited)
            collected = self._pytest.collect(file)
            consumption = watching.close()
            asked = discovery(self._name, file)
            found = [for_test(self._name, file, test) for test in collected.tests]
            if asked.id in wanted:
                if collected.failure is None:
                    outputs = {"goals": goals(self._name, found)}
                    _send(out, Answer(asked.id, "pass", consumption, outputs))
                else:
                    failure = collected.failure
                    _send(out, Answer(asked.id, "fail", consumption, report=failure))
            for test, questions in zip(collected.tests, found, strict=True):
                ids = (questions.setup.id, questions.call.id, questions.cleanup.id)
                if wanted.intersection(ids[:2]):
                    self._call(test, ids, wanted, consumption, out)
            out.close()
            status = 0
        finally:
            os._exit(status)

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


def _send(out: BinaryIO, message: _Message) -> None:
    pickle.dump(message, out)
    out.flush()


class _Stream:
    """Messages from the piece holder until it closes the pipe."""

    def __init__(self, messages: BinaryIO) -> None:
        self._messages = messages

    def __iter__(self) -> "_Stream":
        return self

    def __next__(self) -> _Message:
        try:
            message: _Message = pickle.load(self._messages)  # from its own forked child
        except (EOFError, pickle.UnpicklingError):
            raise StopIteration from None
        return message
