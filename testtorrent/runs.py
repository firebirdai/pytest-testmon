"""The run operations a peer is passed, and what holds in a run, over the generated wire."""

from collections.abc import Mapping, Sequence
from uuid import UUID

from testtorrent.ensure import Refused, accepted, exchange, open_as
from testtorrent.types import (
    JSON,
    Disposition,
    Listed,
    Opened,
    Outcome,
    Page,
    Question,
    Started,
)
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.api.collaboration import cancel_run, complete_run, read_plan, start_attempts
from testtorrent.wire.models import (
    AttemptBatch,
    AttemptBatchItemsItem,
    CollaborationProblem,
    CompletionRequest,
    CompletionRequestOutcome,
    PlanChangeType0,
    PlanSnapshot,
    ReadPlanState,
)
from testtorrent.wire.types import UNSET


class Runs:
    """Holds the client and the two labels every run is opened with: constant."""

    def __init__(self, client: AuthenticatedClient, environment: str, keep: str) -> None:
        self._client = client
        self._environment = environment
        self._keep = keep

    def open(self, run: str, root: str, goals: str) -> Opened:
        receipt = open_as(self._client, run, root, goals, self._environment, self._keep)
        key, cursor = receipt.digest_key or "", receipt.event_cursor or ""
        return Opened(run, root, goals, key, cursor, 0, 0)

    def read(self, run: str, cursor: str | None, limit: int) -> Page:
        snapshot = self._plan(run, cursor, limit)
        listed = tuple(
            Listed(
                change.question,
                change.fragment.state.value,
                change.fragment.answer or None,
                bool(change.fragment.active),
            )
            for change in snapshot.changes.data
            if isinstance(change, PlanChangeType0)
        )
        following = snapshot.changes.meta.next_cursor
        failed = snapshot.summary.failed
        return Page(listed, snapshot.version, snapshot.event_cursor, following, failed)

    def want(self, run: str, ids: Sequence[str]) -> Mapping[str, Question]:
        questions: dict[str, Question] = {}
        for id, node in self._nodes(run, ids).items():
            match node:
                case {"value": {"rule": str(rule), "phase": str(phase), "parameters": dict(p)}}:
                    questions[id] = Question(id, rule, phase, p)
        return questions

    def start(self, run: str, batch: int, items: Sequence[tuple[str, str]]) -> Sequence[Started]:
        body = AttemptBatch(
            items=[AttemptBatchItemsItem(attempt=UUID(a), question=q) for a, q in items]
        )
        receipts = accepted(
            lambda: start_attempts.sync_detailed(UUID(run), batch, client=self._client, body=body)
        ).data
        return [
            Started(question, attempt, receipt.generation, _disposition(receipt.disposition))
            for (attempt, question), receipt in zip(items, receipts, strict=True)
        ]

    def complete(
        self, run: str, version: str, event_cursor: str, final_batch: int, outcome: Outcome
    ) -> bool:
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
        except Refused:
            return False
        return True

    def release(self, run: str) -> None:
        response = cancel_run.sync_detailed(UUID(run), client=self._client)
        if isinstance(response.parsed, CollaborationProblem):
            problem = response.parsed
            raise Refused(problem.type_, response.status_code, problem.detail)

    def counted(self, run: str) -> tuple[int, int]:
        """Questions whose answer holds, and questions to ask."""
        summary = self._plan(run, None, 1).summary
        to_ask = summary.discover + summary.blocked + summary.runnable
        return summary.satisfied + summary.failed, to_ask

    def failures(self, run: str) -> list[tuple[str, str]]:
        """Each found failure's test and report text; pages of what is left and failed."""
        failures: list[tuple[str, str]] = []
        cursor: str | None = None
        while True:
            page = self.read(run, cursor, 1000)
            failed = {x.question: x.answer for x in page.listed if x.state == "failed"}
            if failed:
                failures += self._reports(run, failed)
            cursor = page.next_cursor
            if cursor is None:
                return failures

    def _reports(self, run: str, failed: Mapping[str, str | None]) -> list[tuple[str, str]]:
        questions = self.want(run, list(failed))
        answers = self._nodes(run, [a for a in failed.values() if a])
        texts: dict[str, str] = {}
        for id, node in answers.items():
            match node:
                case {"edges": list(edges)}:
                    for edge in edges:
                        match edge:
                            case {"role": "report", "target": str(target)}:
                                texts[id] = target
        reports = self._nodes(run, list(texts.values()))
        found: list[tuple[str, str]] = []
        for id, answer in failed.items():
            question = questions.get(id)
            name = id
            if question is not None:
                parameters = question.parameters
                name = str(parameters.get("test") or parameters.get("file") or id)
            text = ""
            match reports.get(texts.get(answer or "", "")):
                case {"value": {"text": str(report)}}:
                    text = report
            found.append((name, text))
        return found

    def _nodes(self, run: str, ids: Sequence[str]) -> dict[str, Mapping[str, JSON]]:
        if not ids:
            return {}
        receipt = exchange(self._client, run, want=ids)
        objects = [held.to_dict() for held in receipt.object_ or []]
        return {str(o["id"]): o["node"] for o in objects}

    def _plan(self, run: str, cursor: str | None, limit: int) -> PlanSnapshot:
        return accepted(
            lambda: read_plan.sync_detailed(
                UUID(run),
                client=self._client,
                limit=limit,
                cursor=cursor or UNSET,
                state=ReadPlanState.REMAINING,
            )
        )


def _disposition(wire: object) -> Disposition:
    match str(getattr(wire, "value", wire)):
        case "start":
            return "start"
        case "already answered":
            return "already answered"
        case "rediscover":
            return "rediscover"
        case other:
            raise ValueError(f"unknown start disposition: {other}")
