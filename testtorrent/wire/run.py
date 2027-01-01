"""Hand-made, not generated: `types.Server` as one call of the generated client each."""

import secrets
from collections.abc import Mapping, Sequence
from uuid import UUID

import httpx

from testtorrent.ensure import Refused, accepted, exchange, open_as
from testtorrent.questions import question_of
from testtorrent.types import Fact, Listed, Opened, Outcome, Page, Question, Started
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
    """Holds the client, the two labels every run is opened with and where its reads start: constant."""

    def __init__(self, client: AuthenticatedClient, environment: str, keep: str) -> None:
        self._client = client
        self._environment = environment
        self._keep = keep
        # A random place among the files, the same for every page, so that peers do not collide.
        self._start = secrets.token_hex(8)

    def open(self, run: str, root: str, goals: str) -> Opened:
        receipt = open_as(self._client, run, root, goals, self._environment, self._keep)
        return Opened(
            run, root, goals, receipt.digest_key or "", receipt.event_cursor or "", 0, 0
        )

    def read(self, run: str, cursor: str | None, limit: int) -> Page:
        plan = accepted(
            lambda: read_plan.sync_detailed(
                UUID(run),
                client=self._client,
                state=ReadPlanState.REMAINING,
                limit=limit,
                cursor=cursor or UNSET,
                start=self._start,
            )
        )
        listed = tuple(
            Listed(
                change.question,
                change.fragment.state.value,
                None if isinstance(change.fragment.answer, Unset) else change.fragment.answer,
                change.fragment.active is True,
            )
            for change in plan.changes.data
            if isinstance(change, PlanChangeType0)
        )
        rules = plan.summary.rules
        # Binds and splits are handshakes: only this client's rules count as found or to ask.
        counted = [] if isinstance(rules, Unset) else list(rules.additional_properties.items())
        ours = [counts for rule, counts in counted if rule.startswith("testtorrent.")]
        return Page(
            listed,
            plan.version,
            plan.event_cursor,
            plan.changes.meta.next_cursor,
            plan.summary.failed,
            sum(c.satisfied + c.failed for c in ours),
            sum(c.discover + c.blocked + c.runnable for c in ours),
        )

    def want(self, run: str, ids: Sequence[str]) -> Mapping[str, Question]:
        return {i: question_of(i, fact.node) for i, fact in self.fetch(run, ids).items()}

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

