"""One run's conversation with the server: pin, start, fetch and end.

From conversation.md, "Pin":

> "This is my root." "I lack these nodes." "Here they are."

From conversation.md, "Start":

> Batches are numbered from 1 with no gaps, and a batch sent again returns the same receipts, so a lost reply is answered by sending it again.

From conversation.md, "End":

> A `412` carries the current `version`, `eventCursor` and `summary`: the run reads what changed and sends again.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from urllib3.exceptions import HTTPError
from urllib3.response import BaseHTTPResponse
from urllib3.util.retry import Retry

from testtorrent.nodes.models import (
    AttemptBatch,
    AttemptReceipt,
    CompletionReceipt,
    CompletionRequest,
    ExchangeRequest,
    GraphObject,
    ObservationBatch,
    ObservationReceiptPage,
    PlanSnapshot,
    RunReceipt,
    RunRequest,
)
from testtorrent.swarm.wire import ApiClient, ApiException, CollaborationApi, Configuration


# What a request can raise, for the callers that may not import the wire.
__all__ = ["ApiException", "HTTPError", "Sent", "Session"]

# Seconds to connect and to wait for a reply; a stream that is silent this long is opened again.
_TIMEOUT = (5.0, 60.0)
_FEED_TIMEOUT = (5.0, 30.0)

# At most this many nodes of each kind in one exchange.
_EXCHANGE = 1000


@dataclass(frozen=True)
class Sent:
    """What a run has sent: nodes uploaded and requests made."""

    nodes: int
    requests: int


class Session:
    """The connection of one run, holding the project's key."""

    def __init__(self, url: str, api_key: str, run: UUID) -> None:
        """Address one run of one project."""
        configuration = Configuration(host=url.rstrip("/"))
        # Every request may be sent again: nodes are named by content and batches by number.
        configuration.retries = Retry(
            total=4,
            backoff_factor=0.2,
            allowed_methods=None,
            status_forcelist=(502, 503, 504),
            raise_on_status=False,
        )
        client = ApiClient(configuration, header_name="X-API-Key", header_value=api_key)
        self._api = CollaborationApi(client)
        self._run = run
        self._nodes = self._requests = self._starts = self._reports = 0
        self._held: set[str] = set()
        self.digest_key: bytes | None = None

    def open(self, request: RunRequest) -> RunReceipt:
        """Open the run with its root, goals, `keep` and `base`."""
        self._requests += 1
        receipt = self._api.open_run(self._run, request, _request_timeout=_TIMEOUT)
        self.digest_key = bytes.fromhex(receipt.digest_key)
        return receipt

    def holds(self, identity: str) -> bool:
        """Say whether the server is known to hold a node."""
        return identity in self._held

    def known(self, nodes: Sequence[GraphObject]) -> None:
        """Note nodes the server holds."""
        self._held.update(node.id for node in nodes)

    def pin(self, nodes: Sequence[GraphObject], unasked: Sequence[GraphObject] = ()) -> None:
        """Send `unasked` nodes at once, then what the server says it lacks until it holds them all."""
        byid = {node.id: node for node in nodes}
        under = {edge["target"] for node in byid.values() for edge in node.node.to_dict()["edges"]}
        roots = [identity for identity in byid if identity not in under]
        sending = list(unasked)[:_EXCHANGE]
        cursor: str | None = None
        while True:
            request = ExchangeRequest(
                roots=roots, have=[], want=[], objects=sending, limit=_EXCHANGE, cursor=cursor
            )
            self._requests += 1
            self._nodes += len(sending)
            reply = self._api.exchange_graph(self._run, request, _request_timeout=_TIMEOUT)
            if reply.complete:
                self.known(nodes)
                return
            changes = [change.to_dict() for change in reply.changes.data]
            needed = [byid[c["id"]] for c in changes if c["type"] == "need" and c["id"] in byid]
            cursor = reply.changes.meta.next_cursor
            if not needed and cursor is None and not any(c["type"] == "accepted" for c in changes):
                raise ApiException(status=409, reason="the exchange asks for nothing and is not complete")
            sending = needed[:_EXCHANGE]

    def start(self, batch: AttemptBatch) -> Sequence[AttemptReceipt]:
        """Say which questions this run started; a start claims nothing."""
        self._requests += 1
        number = self._starts + 1
        try:
            receipts = self._api.start_attempts(self._run, number, batch, _request_timeout=_TIMEOUT).data
        except HTTPError:
            # No reply: the server may hold the batch, so its number is not used again.
            self._starts = number
            raise
        self._starts = number
        return receipts

    def fetch(self, root: str, want: Sequence[str]) -> Sequence[GraphObject]:
        """Fetch nodes by name, such as a report that will be printed."""
        return self._fetch([root], want)

    def fetch_each(self, names: Sequence[str]) -> Sequence[GraphObject]:
        """Fetch the nodes the plan names, each its own root."""
        return [
            node
            for start in range(0, len(names), _EXCHANGE)
            for node in self._fetch(names[start : start + _EXCHANGE], names[start : start + _EXCHANGE])
        ]

    def _fetch(self, roots: Sequence[str], want: Sequence[str]) -> Sequence[GraphObject]:
        """Ask for named nodes, page by page."""
        found: list[GraphObject] = []
        cursor: str | None = None
        while True:
            request = ExchangeRequest(
                roots=list(roots), have=[], want=list(want), objects=[], limit=_EXCHANGE, cursor=cursor
            )
            self._requests += 1
            reply = self._api.exchange_graph(self._run, request, _request_timeout=_TIMEOUT)
            changes = [change.to_dict() for change in reply.changes.data]
            found += [
                GraphObject.from_dict({"id": c["id"], "node": c["node"]}) for c in changes if c["type"] == "object"
            ]
            cursor = reply.changes.meta.next_cursor
            if cursor is None:
                return found

    def complete(self, version: str, request: CompletionRequest) -> CompletionReceipt:
        """End the run at one plan version; a peer that was first makes this a 412."""
        self._requests += 1
        return self._api.complete_run(self._run, f'"{version}"', request, _request_timeout=_TIMEOUT)

    def cancel(self) -> None:
        """Release a run that will not finish."""
        self._requests += 1
        self._api.cancel_run(self._run, _request_timeout=_TIMEOUT)

    def sent(self) -> Sent:
        """Count what this run has sent."""
        return Sent(self._nodes, self._requests)

    def read(self, cursor: str | None = None, state: str | None = "remaining") -> PlanSnapshot:
        """Read one page of the plan: of what is left and what failed, unless told otherwise."""
        self._requests += 1
        return self._api.read_plan(
            self._run, state=state, limit=1000, cursor=cursor, _request_timeout=_TIMEOUT
        )

    def follow(self, after: str, last_event_id: str | None) -> BaseHTTPResponse:
        """Open the stream of the run's events; its reader takes the body as it arrives."""
        self._requests += 1
        return self._api.follow_run_without_preload_content(
            self._run, after=after, last_event_id=last_event_id, _request_timeout=_FEED_TIMEOUT
        )

    def report(self, batch_of: ObservationBatch) -> ObservationReceiptPage:
        """Record observations under the next batch number."""
        self._requests += 1
        number = self._reports + 1
        try:
            page = self._api.contribute_observations(self._run, number, batch_of, _request_timeout=_TIMEOUT)
        except HTTPError:
            self._reports = number
            raise
        self._reports = number
        return page

    def reports(self) -> int:
        """Count the observation batches this run has sent."""
        return self._reports
