"""What peers have answered and started, from the run's events, without a thread."""

import select
import time
from collections.abc import Iterator
from uuid import UUID

import httpx
from httpx_sse import ServerSentEvent

from testtorrent.ensure import Refused
from testtorrent.types import Heard
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.api.collaboration import follow_run
from testtorrent.wire.models import ActivityEvent, PlanChangeType0, PlanEvent
from testtorrent.wire.types import UNSET, Unset

QUIET = 0.2
# The longest one call drains a stream that never falls quiet.
LONGEST = 2.0


class Events:
    """One open stream; holds its cursor, one unfinished event and one call's news."""

    def __init__(self, client: AuthenticatedClient, run: str, event_cursor: str) -> None:
        self._client = client
        self._run = run
        self._cursor = event_cursor
        self._over = False
        self._open: tuple[httpx.Response, Iterator[bytes]] | None = None
        self._unread = b""

    def follow(self, event_cursor: str) -> None:
        """Go on from a newer cursor; the same cursor keeps the open stream."""
        if event_cursor != self._cursor:
            self._cursor = event_cursor
            self._close()

    def heard(self) -> Heard:
        """What has arrived since the last call; returns once the stream is quiet."""
        if self._over:
            return Heard(ended=True)
        answered: dict[str, str] = {}
        started: set[str] = set()
        behind = False
        try:
            if self._open is None:
                if self._connect() == 410:
                    return Heard(behind=True)
                behind = self._take(b"", answered, started)
            until = time.monotonic() + LONGEST
            while not self._over and time.monotonic() < until and self._readable():
                assert self._open is not None
                chunk = next(self._open[1], None)
                if chunk is None:
                    self._close()
                    break
                behind |= self._take(chunk, answered, started)
        except (httpx.ReadError, httpx.ReadTimeout, httpx.RemoteProtocolError):
            # The next call resumes from the cursor.
            self._close()
        if self._over:
            self._close()
        return Heard(answered, frozenset(started), behind, self._over)

    def _connect(self) -> int:
        client = self._client.get_httpx_client()
        kwargs = follow_run._get_kwargs(
            UUID(self._run), after=self._cursor or UNSET, last_event_id=self._cursor or UNSET
        )
        kwargs["headers"]["Accept"] = "text/event-stream"
        request = client.build_request(**kwargs, timeout=httpx.Timeout(10))
        response = client.send(request, stream=True)
        if response.status_code == 410:
            response.close()
            return 410
        if response.status_code != 200:
            response.read()
            raise Refused("events", response.status_code, response.text)
        # The server sends a preamble at once, which may already sit in the reader with the headers.
        chunks = response.iter_raw()
        self._open = (response, chunks)
        self._unread = next(chunks, b"")
        return 200

    def _readable(self) -> bool:
        """Whether the server sends something within the quiet window."""
        if self._open is None:
            return False
        # SHORTCUT: the server's stream is unchunked, so the socket says what is unread; a proxy that
        # re-chunks can hold one event back until its 15 s keepalive.
        sock = self._open[0].extensions["network_stream"].get_extra_info("socket")
        return bool(select.select([sock], [], [], QUIET)[0])

    def _take(self, chunk: bytes, answered: dict[str, str], started: set[str]) -> bool:
        """Take every whole event; true when the server asks to go on from a newer cursor."""
        *events, self._unread = (self._unread + chunk).split(b"\n\n")
        behind = False
        for block in events:
            fields: dict[str, str] = {}
            for line in block.decode().splitlines():
                name, colon, value = line.partition(":")
                if colon and name:
                    fields[name] = value.removeprefix(" ")
            self._cursor = fields.get("id", self._cursor)
            event = ServerSentEvent(event=fields.get("event", ""), data=fields.get("data", ""))
            match event.event:
                case "reset":
                    behind = True
                    self._close()
                case "terminal":
                    self._over = True
                case "error":
                    problem = event.json()
                    raise Refused(problem["type"], problem["status"], problem["detail"])
                case "activity":
                    started.add(ActivityEvent.from_dict(event.json()).question)
                case "plan":
                    _changes(PlanEvent.from_dict(event.json()), answered)
        return behind

    def _close(self) -> None:
        if self._open is not None:
            self._open[0].close()
            self._open = None
        self._unread = b""


def _changes(plan: PlanEvent, answered: dict[str, str]) -> None:
    for change in plan.changes.data:
        if not isinstance(change, PlanChangeType0):
            answered[change.question] = ""
            continue
        fragment = change.fragment
        evidence = fragment.evidence if not isinstance(fragment.evidence, Unset) else ""
        if fragment.state.value in ("satisfied", "failed"):
            answered[change.question] = evidence
        else:
            answered.pop(change.question, None)
