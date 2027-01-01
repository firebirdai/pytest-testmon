"""Written by hand, not generated: `types.Server` as one call of the generated client each."""

from collections.abc import Mapping, Sequence
from uuid import UUID

import httpx

from testtorrent.ensure import Refused, accepted, exchange, open_as
from testtorrent.types import JSON, Fact, Listed, Opened, Outcome, Page, Question, Started
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.api.collaboration import cancel_run, complete_run, read_plan, start_attempts
from testtorrent.wire.models import (
    AttemptBatch,
    AttemptBatchItemsItem,
    CompletionRequest,
    CompletionRequestOutcome,
    PlanChangeType0,
    ReadPlanState,
)
from testtorrent.wire.types import UNSET, Unset


class Runs:
    """Holds the client and the two labels every run is opened with: constant."""

    def __init__(self, client: AuthenticatedClient, environment: str, keep: str) -> None:
        self._client = client
        self._environment = environment
        self._keep = keep

    def open(self, run: str, root: str, goals: str) -> Opened:
        receipt = open_as(self._client, run, root, goals, self._environment, self._keep)
        return Opened(
            run, root, goals, receipt.digest_key or "", receipt.event_cursor or "", 0, 0
        )

    def read(self, run: str, cursor: str | None, limit: int) -> Page:
        snapshot = accepted(
            lambda: read_plan.sync_detailed(
                UUID(run),
                client=self._client,
                state=ReadPlanState.REMAINING,
                limit=limit,
                cursor=cursor or UNSET,
            )
        )
        listed = tuple(
            Listed(
                change.question,
                change.fragment.state.value,
                None if isinstance(change.fragment.answer, Unset) else change.fragment.answer,
                change.fragment.active is True,
            )
            for change in snapshot.changes.data
            if isinstance(change, PlanChangeType0)
        )
        return Page(
            listed,
            snapshot.version,
            snapshot.event_cursor,
            snapshot.changes.meta.next_cursor,
            snapshot.summary.failed,
        )

    def want(self, run: str, ids: Sequence[str]) -> Mapping[str, Question]:
        return {i: _question(i, fact.node) for i, fact in self.fetch(run, ids).items()}

    def fetch(self, run: str, ids: Sequence[str]) -> Mapping[str, Fact]:
        """At most 1,000 ids, as one exchange."""
        if not ids:
            return {}
        receipt = exchange(self._client, run, want=ids)
        held = (item.to_dict() for item in receipt.object_)
        return {item["id"]: Fact(item["id"], item["node"]) for item in held}

    def start(self, run: str, batch: int, items: Sequence[tuple[str, str]]) -> Sequence[Started]:
        """Start (attempt, question) pairs."""
        body = AttemptBatch(
            items=[AttemptBatchItemsItem(attempt=UUID(a), question=q) for a, q in items]
        )
        page = accepted(
            lambda: start_attempts.sync_detailed(
                UUID(run), batch, client=self._client, body=body
            )
        )
        return [
            Started(question, attempt, got.generation, got.to_dict()["disposition"])
            for (attempt, question), got in zip(items, page.data, strict=True)
        ]

    def complete(
        self, run: str, version: str, event_cursor: str, final_batch: int, outcome: Outcome
    ) -> bool:
        """False when the server refuses."""
        body = CompletionRequest(
            event_cursor=event_cursor,
            final_batch=final_batch,
            outcome=CompletionRequestOutcome(outcome),
        )
        try:
            accepted(
                lambda: complete_run.sync_detailed(
                    UUID(run), client=self._client, body=body, if_match=f'"{version}"'
                )
            )
        except Refused as refused:
            if refused.status in (409, 412, 422):
                return False
            raise
        return True

    def release(self, run: str) -> None:
        try:
            reply = cancel_run.sync_detailed(UUID(run), client=self._client)
        except httpx.RemoteProtocolError:
            reply = cancel_run.sync_detailed(UUID(run), client=self._client)
        if reply.status_code != 204:
            raise Refused("release", reply.status_code, reply.content.decode(errors="replace"))


def _question(id: str, node: Mapping[str, JSON]) -> Question:
    match node:
        case {
            "value": {"rule": str(rule), "phase": str(phase), "parameters": dict(parameters)},
            "edges": list(edges),
        }:
            targets = {
                str(edge["role"]): str(edge["target"]) for edge in edges if isinstance(edge, dict)
            }
            return Question(id, rule, phase, parameters, targets)
        case _:
            raise ValueError(f"not a question fact: {id}")
