"""One peer for each processor core: starts them, waits, prints and gives the verdict."""

import os
import pickle
import signal
import sys
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import IO, Protocol

from testtorrent import terminal
from testtorrent.settings import Settings
from testtorrent.types import Opened, Receipt


@dataclass(frozen=True)
class Trouble:
    """A question and why it fails the invocation; the question is empty when none is to blame."""

    question: str
    reason: str


@dataclass(frozen=True)
class Left:
    """How one peer left; grows with its troubles and the questions it asked."""

    receipt: Receipt
    troubles: tuple[Trouble, ...] = ()
    duplicates: int = 0
    new: int = 0
    # The ids this peer asked, 32 bytes each: two peers naming one is a duplicate start.
    ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Standing:
    """What holds for a run: question counts and found failures as (name, report text)."""

    found: int
    to_ask: int
    failures: tuple[tuple[str, str], ...] = ()


class Session(Protocol):
    """What the parent is passed; `peer` is called in a forked child."""

    def traceable(self) -> bool: ...

    def say(self, line: str) -> None: ...

    def ensure(self) -> Opened: ...

    def standing(self, opened: Opened) -> Standing: ...

    def peer(self, opened: Opened) -> Left: ...

    def release(self, run: str) -> None: ...


def invoke(settings: Settings, session: Session) -> int | None:
    """The exit status; None when there is no file trace, so pytest runs as usual."""
    if not session.traceable():
        session.say(terminal.no_file_trace())
        return None
    try:
        opened = session.ensure()
    except Exception as error:
        session.say(terminal.refusal(_reason(error)))
        return 1
    try:
        return _verdict(settings, session, opened)
    except Exception as error:
        session.say(terminal.refusal(_reason(error)))
        return 1
    finally:
        session.release(opened.run)


def _verdict(settings: Settings, session: Session, opened: Opened) -> int:
    session.say(terminal.root(opened.held, opened.new))
    before = session.standing(opened)
    session.say(terminal.questions(before.found, before.to_ask))
    for name, report in before.failures:
        session.say(terminal.found_failure(name, report))
    left = _swarm(settings.peers, session, opened)
    failed = bool(before.failures)
    reasons: Counter[str] = Counter()
    asked = duplicates = new = 0
    ids: set[str] = set()
    for peer, left_with in left:
        if isinstance(left_with, Trouble):
            session.say(terminal.failure(peer, left_with.question, left_with.reason))
            failed = True
            continue
        receipt = left_with.receipt
        asked += receipt.asked
        duplicates += left_with.duplicates + len(ids & left_with.ids)
        ids |= left_with.ids
        new += left_with.new
        reasons.update(receipt.not_shared)
        for trouble in (*left_with.troubles, *_unbalanced(receipt)):
            session.say(terminal.failure(peer, trouble.question, trouble.reason))
            failed = True
    after = session.standing(opened)
    if reasons:
        session.say(terminal.not_shared(reasons))
    if duplicates:
        session.say(terminal.duplicates(duplicates))
    questions = after.found + after.to_ask
    # A question a dead peer never answered is neither found nor asked.
    found = max(min(questions - (asked - duplicates), after.found), 0)
    facts = opened.held + opened.new + new
    session.say(terminal.last(found, asked, opened.new + new, facts))
    return int(failed)


def _unbalanced(receipt: Receipt) -> Sequence[Trouble]:
    unshared = sum(receipt.not_shared.values())
    if receipt.asked == receipt.shared + unshared:
        return ()
    reason = f"asked {receipt.asked}, shared {receipt.shared}, not shared {unshared}"
    return (Trouble("", reason),)


def _reason(error: BaseException) -> str:
    return f"{type(error).__name__}: {error}"


def _swarm(
    peers: int, session: Session, opened: Opened
) -> list[tuple[int, Left | Trouble]]:
    """Fork the peers and wait for each; one file per peer holds what it left with."""
    running: dict[int, tuple[int, IO[bytes]]] = {}
    ended: list[tuple[int, Left | Trouble]] = []
    try:
        for peer in range(1, peers + 1):
            leaving = tempfile.TemporaryFile()
            sys.stdout.flush()
            pid = os.fork()
            if pid == 0:
                _child(session, opened, leaving)
            running[pid] = (peer, leaving)
        for pid in list(running):
            _, status = os.waitpid(pid, 0)
            peer, leaving = running.pop(pid)
            ended.append((peer, _read(leaving, os.waitstatus_to_exitcode(status))))
    finally:
        for pid in running:
            os.kill(pid, signal.SIGTERM)
            os.waitpid(pid, 0)
    return ended


def _child(session: Session, opened: Opened, leaving: IO[bytes]) -> None:
    status = 1
    try:
        left_with: Left | Trouble
        try:
            left_with = session.peer(opened)
            status = 0
        except BaseException as error:
            left_with = Trouble("", _reason(error))
        pickle.dump(left_with, leaving)
        leaving.flush()
        sys.stdout.flush()
    finally:
        os._exit(status)


def _read(leaving: IO[bytes], status: int) -> Left | Trouble:
    """A peer that left nothing has no completion or release receipt."""
    with leaving:
        leaving.seek(0)
        data = leaving.read()
    if not data:
        reason = f"exited {status} without a completion or release receipt"
        return Trouble("", reason)
    left_with: Left | Trouble = pickle.loads(data)  # from its own forked child
    return left_with
