"""What peers have answered and started, from the run's events, without a thread."""

import httpx
from httpx_sse import EventSource, ServerSentEvent

from testtorrent.ensure import Refused
from testtorrent.types import Heard
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.models import ActivityEvent, PlanChangeType0, PlanEvent
from testtorrent.wire.types import Unset

QUIET = 0.2


class Events:
    """One stream resumed by Last-Event-ID; holds the cursor only, and one call's news."""

    def __init__(self, client: AuthenticatedClient, run: str, event_cursor: str) -> None:
        self._client = client
        self._run = run
        self._cursor = event_cursor
        self._over = False

    def follow(self, event_cursor: str) -> None:
        """Go on from a newer cursor."""
        self._cursor = event_cursor

    def heard(self) -> Heard:
        """What has arrived since the last call; returns once the stream is quiet."""
        if self._over:
            return Heard(ended=True)
        answered: dict[str, str] = {}
        started: set[str] = set()
        behind = False
        # SHORTCUT: one request per call, as no thread may read; revisit if hearing shows in request counts.
        try:
            with self._client.get_httpx_client().stream(
                "GET",
                f"/v2/runs/{self._run}/events",
                params={"after": self._cursor},
                headers={"Accept": "text/event-stream", "Last-Event-ID": self._cursor},
                timeout=httpx.Timeout(10, read=QUIET),
            ) as response:
                if response.status_code == 410:
                    return Heard(behind=True)
                if response.status_code != 200:
                    response.read()
                    raise Refused("events", response.status_code, response.text)
                for event in EventSource(response).iter_sse():
                    self._cursor = event.id or self._cursor
                    if event.event == "reset":
                        behind = True
                    elif event.event == "terminal":
                        self._over = True
                        break
                    else:
                        self._take(event, answered, started)
        except (httpx.ReadTimeout, httpx.RemoteProtocolError):
            pass
        return Heard(answered, frozenset(started), behind, self._over)

    def _take(self, event: ServerSentEvent, answered: dict[str, str], started: set[str]) -> None:
        if event.event == "error":
            problem = event.json()
            raise Refused(problem["type"], problem["status"], problem["detail"])
        if event.event == "activity":
            started.add(ActivityEvent.from_dict(event.json()).question)
        if event.event != "plan":
            return
        for change in PlanEvent.from_dict(event.json()).changes.data:
            if not isinstance(change, PlanChangeType0):
                answered[change.question] = ""
                continue
            fragment = change.fragment
            evidence = fragment.evidence if not isinstance(fragment.evidence, Unset) else ""
            if fragment.state.value in ("satisfied", "failed"):
                answered[change.question] = evidence
            else:
                answered.pop(change.question, None)
