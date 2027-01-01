"""The live stream of peers' starts and answers.

From conversation.md, "Feed":

> `after`, or the `Last-Event-ID` header, resumes the stream after a disconnect without losing an event. A `410` means the cursor is older than what the server holds: the run reads the plan again and follows from that plan's `eventCursor`.
"""

import json
import threading
from collections.abc import Iterator
from datetime import datetime, timezone

from testtorrent.nodes.models import ActivityEvent, PlanEvent, PlanFragment, PlanSnapshot, TerminalEvent
from testtorrent.swarm.session import ApiException, HTTPError, Session
from testtorrent.swarm.store import Store

Event = PlanEvent | ActivityEvent | TerminalEvent | PlanSnapshot

# Seconds between two attempts to reach a feed that could not be reached.
_PAUSE = 0.5


def events(session: Session, after: str, stopped: threading.Event) -> Iterator[Event]:
    """Follow the run's events from a cursor, reconnecting without losing one."""
    # A plan is yielded instead of the events that can no longer be had.
    last: str | None = None
    while not stopped.is_set():
        try:
            response = session.follow(after, last)
            if response.status == 200:
                for kind, identity, data in _messages(iter(lambda: response.read1(65536), b"")):
                    if kind == "reset":
                        break
                    if kind == "terminal":
                        yield TerminalEvent.from_dict(json.loads(data))
                        return
                    if kind == "plan":
                        yield PlanEvent.from_dict(json.loads(data))
                    elif kind == "activity":
                        yield ActivityEvent.from_dict(json.loads(data))
                    elif kind == "error":
                        break
                    last = identity or last
                else:
                    stopped.wait(_PAUSE)
                    continue
                if kind == "error":
                    stopped.wait(_PAUSE)
                    continue
            elif response.status != 410:
                response.release_conn()
                if response.status < 500:
                    return
                stopped.wait(_PAUSE)
                continue
            response.close()
            page = Store(session).left()
            after, last = page.event_cursor, None
            yield page
        except (HTTPError, ApiException, OSError):
            stopped.wait(_PAUSE)


def _messages(chunks: Iterator[bytes]) -> Iterator[tuple[str, str | None, str]]:
    """Read server-sent events: the name, the id and the data of each."""
    held = b""
    kind, identity, data = "message", None, []
    for chunk in chunks:
        held += chunk
        while b"\n" in held:
            raw, _, held = held.partition(b"\n")
            line = raw.decode().rstrip("\r")
            if not line:
                if data or kind != "message":
                    yield kind, identity, "\n".join(data)
                kind, identity, data = "message", None, []
                continue
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                kind = value
            elif field == "id":
                identity = value
            elif field == "data":
                data.append(value)


class Watch:
    """What the peers have answered and started since this run read its plan."""

    def __init__(self, session: Session, page: PlanSnapshot) -> None:
        """Follow the run from the plan it was read at."""
        self._left: dict[str, PlanFragment] = {}
        # Questions seen to be answered: a question the run never saw listed is not among them.
        self._settled: set[str] = set()
        self._active: dict[str, datetime] = {}
        self._lock = threading.Lock()
        self._stopped = threading.Event()
        self._read(page)
        follower = threading.Thread(
            target=self._follow, args=(session, page.event_cursor), name="testtorrent-feed", daemon=True
        )
        follower.start()

    def answered(self, *questions: str) -> bool:
        """Say whether one of these questions was seen answered and none is still to be answered."""
        with self._lock:
            found = [self._left.get(question) for question in questions]
            settled = any(question in self._settled for question in questions)
        return settled and all(listed is None or listed.state in ("satisfied", "failed") for listed in found)

    def started(self, question: str) -> bool:
        """Say whether a peer is working on a question."""
        with self._lock:
            listed = self._left.get(question)
            expires = self._active.get(question)
        if expires is not None and expires > datetime.now(timezone.utc):
            return True
        return bool(listed and listed.active)

    def raced(self, question: str) -> bool:
        """Say whether a peer announced that it started a question, however long ago."""
        with self._lock:
            return question in self._active

    def listed(self) -> dict[str, PlanFragment]:
        """Give what is left and what failed, as of now."""
        with self._lock:
            return dict(self._left)

    def stop(self) -> None:
        """Stop following."""
        self._stopped.set()

    def _follow(self, session: Session, after: str) -> None:
        """Keep what each event says."""
        for event in events(session, after, self._stopped):
            if isinstance(event, ActivityEvent):
                with self._lock:
                    self._active[event.question] = event.expires_at
            elif isinstance(event, PlanEvent):
                self._change(event.changes.data)
            elif isinstance(event, PlanSnapshot):
                self._read(event)

    def _read(self, page: PlanSnapshot) -> None:
        """Take a whole plan, unless it lists only the names another question waits for."""
        binds = (page.summary.rules or {}).get("bind.process")
        if binds is not None and binds.discover + binds.blocked + binds.runnable:
            return
        with self._lock:
            before, self._left = set(self._left), {}
        self._change(page.changes.data)
        with self._lock:
            self._settled |= before - set(self._left)

    def _change(self, changes: list) -> None:
        """Add what is listed and drop what was removed."""
        with self._lock:
            for change in (change.to_dict() for change in changes):
                question = change["question"]
                if change["type"] == "upsert":
                    self._left[question] = PlanFragment.from_dict(change["fragment"])
                    if self._left[question].state in ("satisfied", "failed"):
                        self._settled.add(question)
                    else:
                        self._settled.discard(question)
                else:
                    self._left.pop(question, None)
                    self._settled.add(question)
