"""The ordinary controller's incremental mirror of the service execution plan."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from heapq import heappop, heappush
from testmon.graph import ProtocolError, is_address
from testmon.http import Page, ResourceError, SessionError
from testmon.read_guard import reading_input
from testmon.run_api import Event, RunAPI
from threading import Event as Signal, RLock, Thread
from time import time


STATES = frozenset({"discover", "blocked", "runnable", "satisfied", "failed"})


UTC_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)"
)


@dataclass(frozen=True, slots=True)
class Position:
    """Opaque consistency coordinates returned together by the server."""

    version: str
    event_cursor: str


class Plan:
    """Apply named fragments from a consistent read and its following event stream."""

    def __init__(self, input_root: str):
        self.input = input_root
        self.position: Position | None = None
        self.fragments: dict[str, dict] = {}
        self.failed_observations: set[str] = set()
        # Goals a later change replaced with the question that answered them.
        self.answered_elsewhere: set[str] = set()
        self._lock = RLock()
        # Events of each kind received, and questions they showed as answered.
        self.signals: Counter[str] = Counter()
        self._activity: dict[str, float] = {}
        self._expiry: list[tuple[float, str]] = []
        self._hint_sequence = 0
        self._exhausted: dict[int, tuple[int, float, int]] = {}

    @staticmethod
    def _apply(target: dict[str, dict], changes: Page) -> None:
        for change in changes.data:
            if not isinstance(change, dict) or not is_address(
                question := change.get("question")
            ):
                raise ProtocolError("invalid execution plan change")
            kind = change.get("type")
            if kind == "remove":
                target.pop(question, None)
            elif kind == "upsert":
                fragment = change.get("fragment")
                if (
                    not isinstance(fragment, dict)
                    or fragment.get("question") != question
                    or fragment.get("state") not in STATES
                    or not is_address(fragment.get("dependencies"))
                ):
                    raise ProtocolError("invalid execution plan fragment")
                target[question] = fragment
            else:
                raise ProtocolError("unknown execution plan change")

    def refresh(self, api: RunAPI, *, incremental: bool = False) -> None:
        cursor = None
        consistent = None
        base = self.position if incremental else None
        since = base.version if base is not None else None
        staged = []
        while True:
            reply = api.plan(cursor, since=since)
            if (
                not isinstance(reply, dict)
                or reply.get("input") != self.input
                or not isinstance(reply.get("version"), str)
                or not isinstance(reply.get("eventCursor"), str)
                or not isinstance(reply.get("summary"), dict)
            ):
                raise ProtocolError("invalid or unpinned execution plan")
            position = Position(reply["version"], reply["eventCursor"])
            if consistent is not None and consistent != position:
                raise ProtocolError("paged execution plan crossed a snapshot boundary")
            consistent = position
            page = Page.parse(reply.get("changes"))
            self._apply({}, page)
            staged.extend(page.data)
            if page.next_cursor is None:
                with self._lock:
                    if base is not None and self.position != base:
                        raise ProtocolError(
                            "execution plan advanced during an incremental read"
                        )
                    if base is None:
                        self.fragments.clear()
                        self._activity.clear()
                        self._expiry.clear()
                        self._exhausted.clear()
                        self.answered_elsewhere.clear()
                    self._apply(self.fragments, Page(tuple(staged), None))
                    self._forget_resolved_activity(staged)
                    self._remember_failures(staged)
                    if base is not None:
                        self._note_replaced(staged)
                    self.position = consistent
                return
            if page.next_cursor == cursor:
                raise ProtocolError("execution plan page cursor did not advance")
            cursor = page.next_cursor

    def apply(self, event: Event) -> bool:
        """Apply a delta, or return false when the controller must re-list."""
        with self._lock:
            if self.position is None:
                return False
            if self.position.event_cursor == event.id:
                return True
            self.signals[event.kind] += 1
            if event.kind == "activity":
                self._record_activity(event.data)
                self.position = Position(self.position.version, event.id)
                return True
            if event.kind == "terminal":
                self.position = Position(self.position.version, event.id)
                return True
            if event.kind == "reset":
                return False
            if event.kind != "plan" or event.data.get("from") != self.position.version:
                return False
            version = event.data.get("version")
            if not isinstance(version, str):
                raise ProtocolError("missing execution plan delta version")
            changes = Page.parse(event.data.get("changes"))
            if changes.next_cursor is not None:
                return False
            # Validate the complete delta before mutating the live mirror.
            self._apply({}, changes)
            self._apply(self.fragments, changes)
            self.signals["answered"] += sum(
                change.get("fragment", {}).get("state") == "satisfied"
                for change in changes.data
            )
            self._forget_resolved_activity(changes.data)
            self._remember_failures(changes.data)
            self._note_replaced(changes.data)
            self.position = Position(version, event.id)
            return True

    def _note_replaced(self, changes) -> None:
        """A goal removed as another question passes was answered by a peer.

        A change does not say which pass replaced which goal, so one that also
        brings a failure shows nothing: those tests then run.
        """
        states = {change.get("fragment", {}).get("state") for change in changes}
        if "failed" in states:
            self.answered_elsewhere.clear()
        elif "satisfied" in states:
            self.answered_elsewhere.update(
                change["question"] for change in changes if change["type"] == "remove"
            )

    def answered(self, question: str) -> bool:
        """Whether the plan shows this goal as passed."""
        if fragment := self.fragments.get(question):
            return fragment.get("state") == "satisfied"
        return question in self.answered_elsewhere

    def _record_activity(self, data: dict) -> None:
        question = data.get("question")
        expiry = data.get("expiresAt")
        if (
            not is_address(question)
            or not isinstance(expiry, str)
            or UTC_TIMESTAMP.fullmatch(expiry) is None
        ):
            raise ProtocolError("invalid peer activity hint")
        try:
            finish = datetime.fromisoformat(expiry).timestamp()
        except (ValueError, OverflowError, OSError) as error:
            raise ProtocolError("invalid peer activity expiry") from error
        now = time()
        self._expire_activity(now)
        if finish > max(now, self._activity.get(question, 0)):
            self._activity[question] = finish
            heappush(self._expiry, (finish, question))
            self._hint_sequence += 1

    def under_way(self, question: str) -> bool:
        """Whether a peer has started this question and may still answer it."""
        with self._lock:
            self._expire_activity(time())
            fragment = self.fragments.get(question, {})
            return question in self._activity or bool(fragment.get("active"))

    def _expire_activity(self, now: float) -> None:
        while self._expiry and self._expiry[0][0] <= now:
            expiry, question = heappop(self._expiry)
            if self._activity.get(question) == expiry:
                self._activity.pop(question)

    def _forget_resolved_activity(self, changes: Iterable[dict]) -> None:
        for change in changes:
            if (
                change["type"] == "remove"
                or change.get("fragment", {}).get("state") in {"satisfied", "failed"}
            ) and self._activity.pop(change["question"], None) is not None:
                self._hint_sequence += 1

    def preferred_offset(
        self, queue: int, size: int, candidates: Iterable[tuple[int, str | None]]
    ) -> int:
        """Prefer an available scope. Always return a choice when all peers are busy."""
        with self._lock:
            now = time()
            self._expire_activity(now)
            if not self._activity:
                return 0
            revision, expires, previous_size = self._exhausted.get(queue, (-1, 0, 0))
            if (
                revision == self._hint_sequence
                and now < expires
                and size <= previous_size
            ):
                return 0
            shortest = float("inf")
            for offset, question in candidates:
                expiry = self._activity.get(question, 0) if question is not None else 0
                if expiry <= now:
                    return offset
                shortest = min(shortest, expiry)
            self._exhausted[queue] = (self._hint_sequence, shortest, size)
            return 0

    def _remember_failures(self, changes) -> None:
        self.failed_observations.update(
            change["question"]
            for change in changes
            if change.get("fragment", {}).get("state") == "failed"
        )


class PlanWatch:
    """Keep one reconnecting event stream per ordinary controller."""

    def __init__(self, api: RunAPI, plan: Plan):
        self.api = api
        self.plan = plan
        self.stop = Signal()
        self.reconciliations: Counter[str] = Counter()
        self.thread = Thread(target=self._follow, name="testmon-plan", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def _follow(self) -> None:
        audit = reading_input.set(True)
        try:
            self._follow_events()
        finally:
            reading_input.reset(audit)

    def _follow_events(self) -> None:
        refresh = "full" if self.plan.position is None else None
        delay = 0.2
        while not self.stop.is_set():
            try:
                if refresh is not None or self.plan.position is None:
                    mode = refresh or "full"
                    self.plan.refresh(self.api, incremental=mode == "delta")
                    self.reconciliations[mode] += 1
                    refresh = None
                for event in self.api.events(self.plan.position.event_cursor):
                    if self.stop.is_set():
                        return
                    if not self.plan.apply(event):
                        self.reconciliations[
                            "reset" if event.kind == "reset" else "gap"
                        ] += 1
                        refresh = "delta"
                        break
                    if event.kind == "terminal":
                        return
                delay = 0.2
            except ResourceError as error:
                if error.status == 410:
                    refresh = "full"
                    self.reconciliations["expired"] += 1
                else:
                    self.reconciliations[f"http{error.status}"] += 1
                delay = min(delay * 2, 3)
            except ProtocolError:
                self.reconciliations["protocol"] += 1
                refresh = "delta" if refresh != "delta" else "full"
                delay = min(delay * 2, 3)
            except SessionError:
                self.reconciliations["disconnect"] += 1
                delay = min(delay * 2, 3)
            self.stop.wait(delay)

    def close(self) -> None:
        self.stop.set()
        self.api.http.stop_events()
        if self.thread.ident is not None:
            self.thread.join(timeout=3)
        self.api.http.close()
