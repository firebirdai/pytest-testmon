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
    ExchangeReceipt,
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

# At most this many nodes of each kind in one exchange, and this many bytes of objects.
_EXCHANGE = 1000
_BYTES = 900_000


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
        """Send `unasked` nodes at once, then walk down by id to what the server lacks and send it."""
        byid = {node.id: node for node in nodes}
        under = {identity: [edge["target"] for edge in node.node.to_dict()["edges"]] for identity, node in byid.items()}
        children = {target for targets in under.values() for target in targets}
        self._send(unasked)
        # A held node means a held subtree, so nothing is asked below one.
        asked = [identity for identity in byid if identity not in children and identity not in self._held]
        seen = set(asked)
        missing: dict[str, None] = {}
        while asked:
            need: set[str] = set()
            for start in range(0, len(asked), _EXCHANGE):
                need.update(self._exchange(ids=asked[start : start + _EXCHANGE]).need)
            self._held.update(identity for identity in asked if identity not in need)
            below = []
            for identity in asked:
                if identity not in need:
                    continue
                missing[identity] = None
                for target in under[identity]:
                    if target in byid and target not in seen and target not in self._held:
                        seen.add(target)
                        below.append(target)
            asked = below
        refused = self._send(_children_first(missing, under, byid))
        if refused:
            raise ApiException(status=409, reason=f"the server did not accept {len(refused)} nodes")

    def _send(self, objects: Sequence[GraphObject]) -> list[str]:
        """Add objects, as many requests as their number and size need; give those not accepted."""
        refused: list[str] = []
        batch: list[GraphObject] = []
        size = 0
        for node in objects:
            length = len(node.to_json())
            if batch and (len(batch) == _EXCHANGE or size + length > _BYTES):
                refused += self._add(batch)
                batch, size = [], 0
            batch.append(node)
            size += length
        if batch:
            refused += self._add(batch)
        return refused

    def _add(self, batch: list[GraphObject]) -> list[str]:
        """Send one request of objects."""
        reply = self._exchange(objects=batch)
        self._held.update(reply.accepted)
        return reply.need

    def _exchange(
        self,
        ids: Sequence[str] = (),
        objects: Sequence[GraphObject] = (),
        want: Sequence[str] = (),
    ) -> ExchangeReceipt:
        """Make one exchange."""
        self._requests += 1
        self._nodes += len(objects)
        request = ExchangeRequest(ids=list(ids), objects=list(objects), want=list(want))
        return self._api.exchange_graph(self._run, request, _request_timeout=_TIMEOUT)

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

    def fetch(self, want: Sequence[str]) -> Sequence[GraphObject]:
        """Fetch nodes by name, such as a report that will be printed."""
        found: list[GraphObject] = []
        for start in range(0, len(want), _EXCHANGE):
            reply = self._exchange(want=want[start : start + _EXCHANGE]).to_dict()
            found += [GraphObject.from_dict(node) for node in reply["object"]]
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


def _children_first(
    missing: dict[str, None], under: dict[str, list[str]], byid: dict[str, GraphObject]
) -> list[GraphObject]:
    """Order the missing nodes so that each follows every missing child it names."""
    ordered: list[GraphObject] = []
    seen: set[str] = set()
    for first in missing:
        stack = [(first, False)]
        while stack:
            identity, done = stack.pop()
            if done:
                ordered.append(byid[identity])
            elif identity not in seen:
                seen.add(identity)
                stack.append((identity, True))
                stack.extend((target, False) for target in under[identity] if target in missing and target not in seen)
    return ordered
