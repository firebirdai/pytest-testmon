"""Ensure what an answer consumed, then report it; keep asked ids, disagreements and counts."""

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from uuid import UUID

from testtorrent.ensure import accepted, ensure, exchange
from testtorrent.questions import named
from testtorrent.types import JSON, Answer, Counts, Fact, Outcome, Server, Started
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.api.collaboration import contribute_observations
from testtorrent.wire.models import ObservationBatch, ObservationBatchItemsItem

FAN = 256
TYPES = {"file": "file", "listing": "directory", "env": "environment", "package": "package"}


@dataclass(frozen=True)
class Disagreement:
    """Two outcomes of one question under the same consumed facts."""

    question: str
    asked: Outcome
    standing: str


class Reporter:
    """Holds three ids for each question asked; waiting answers only until the next report."""

    def __init__(self, client: AuthenticatedClient, run: str, name: Callable[[str], str]) -> None:
        self._client = client
        self._run = run
        self._name = name
        self._batch = 0
        self._waiting: list[tuple[ObservationBatchItemsItem, list[Fact]]] = []
        self._asked: dict[str, tuple[str, Outcome] | None] = {}
        self._awaiting: dict[str, str] = {}
        self._not_shared: Counter[str] = Counter()
        self._shared = 0
        self._failed = 0
        self.disagreements: list[Disagreement] = []

    def land(self, answer: Answer, started: Started) -> None:
        self._failed += answer.outcome == "fail"
        reason = answer.consumption.not_shared
        if reason is not None:
            self._asked[answer.question] = None
            self._not_shared[reason] += 1
            return
        facts: list[Fact] = []
        dependencies = self._group("dependencies", self._inputs(answer, facts), facts)
        edges = {"question": answer.question, "declaration": answer.question}
        edges["dependencies"] = dependencies
        for output, closure in answer.outputs.items():
            facts.extend(closure)
            edges[f"output:{output}"] = closure[-1].id
        if answer.report:
            text = answer.report.encode()[:65536].decode(errors="ignore")
            edges["report"] = self._fact("text", {"text": text}, {}, facts)
        covered = {q: self._awaiting.pop(q, seen) for q, seen in answer.covers.items()}
        covered = {q: seen for q, seen in covered.items() if seen}
        if covered:
            edges["covers"] = self._group("covers", covered, facts)
        value: dict[str, JSON] = {
            "attempt": started.attempt,
            "generation": started.generation,
            "outcome": answer.outcome,
        }
        evidence = self._fact("observation", value, edges, facts)
        self._asked[answer.question] = (dependencies, answer.outcome)
        report = ObservationBatchItemsItem(
            attempt=UUID(started.attempt),
            generation=started.generation,
            question=answer.question,
            evidence=evidence,
        )
        self._waiting.append((report, facts))
        self.flush()

    def flush(self) -> None:
        """One batch of everything already waiting; its facts are held before it is sent."""
        if not self._waiting:
            return
        ensure(self._client, self._run, [f for _, facts in self._waiting for f in facts])
        reports = [report for report, _ in self._waiting]
        body = ObservationBatch(items=reports)
        number = self._batch + 1
        receipts = accepted(
            lambda: contribute_observations.sync_detailed(
                UUID(self._run), number, client=self._client, body=body
            )
        ).data
        self._batch = number
        self._waiting = []
        for report, receipt in zip(reports, receipts, strict=True):
            disposition = receipt.disposition.value
            if disposition == "rediscover":
                self._not_shared[disposition] += 1
                continue
            self._shared += 1
            if disposition == "applied" and receipt.decision:
                mine = self._asked[report.question]
                if mine is not None and mine[1] == "pass":
                    self._awaiting[report.question] = receipt.decision
            elif receipt.decision:
                self._compare(report.question, receipt.decision)

    def hear(self, answered: Mapping[str, str]) -> None:
        """Compare what peers answered with what this peer asked."""
        for question, standing in answered.items():
            if standing and self._asked.get(question):
                self._compare(question, standing)

    def asked(self, question: str) -> bool:
        return question in self._asked

    def counts(self) -> Counts:
        return Counts(
            asked=len(self._asked),
            shared=self._shared,
            not_shared=dict(self._not_shared),
            final_batch=self._batch,
            failed=self._failed,
        )

    def _compare(self, question: str, standing: str) -> None:
        mine = self._asked[question]
        if mine is None:
            return
        for held in exchange(self._client, self._run, want=[standing]).object_:
            node = held.to_dict()["node"]
            targets = {edge["role"]: edge["target"] for edge in node["edges"]}
            outcome = node["value"].get("outcome")
            found = Disagreement(question, mine[1], str(outcome))
            if targets.get("dependencies") == mine[0] and outcome != mine[1]:
                if found not in self.disagreements:
                    self.disagreements.append(found)

    def _fact(
        self, kind: str, value: Mapping[str, JSON], edges: Mapping[str, str], facts: list[Fact]
    ) -> str:
        listed: list[JSON] = [{"role": role, "target": edges[role]} for role in sorted(edges)]
        facts.append(named(self._name, kind, value, listed))
        return facts[-1].id

    def _inputs(self, answer: Answer, facts: list[Fact]) -> dict[str, str]:
        leaves: list[str] = []
        for consumed in answer.consumption.consumed:
            slot = str(consumed["slot"])
            digest = consumed.get("digest")
            value: dict[str, JSON] = {
                "slot": slot,
                "type": consumed.get("type") or TYPES.get(slot.partition(":")[0], "name"),
                "presence": consumed.get("presence") or ("present" if digest else "absent"),
            }
            if digest:
                value["digest"] = digest
            leaves.append(self._fact("input", value, {}, facts))
        return _numbered(sorted(set(leaves)))

    def _group(self, purpose: str, edges: Mapping[str, str], facts: list[Fact]) -> str:
        """A group of bounded facts: past `FAN` members it is groups of groups."""
        if len(edges) > FAN and purpose == "dependencies":
            members = list(edges.values())
            parts = [members[i : i + FAN] for i in range(0, len(members), FAN)]
            edges = _numbered([self._group(purpose, _numbered(p), facts) for p in parts])
        value: dict[str, JSON] = {"purpose": purpose, "count": len(edges)}
        return self._fact("group", value, edges, facts)


def standing(server: Server, run: str) -> tuple[int, int, list[tuple[str, str]]]:
    """Questions found, questions to ask, and each found failure's test and report text."""
    first = server.read(run, None, 1)
    failures: list[tuple[str, str]] = []
    cursor: str | None = None
    while first.failed:
        page = server.read(run, cursor, 1000)
        failed = {x.question: x.answer for x in page.listed if x.state == "failed"}
        failures += _reports(server, run, failed)
        cursor = page.next_cursor
        if cursor is None:
            break
    return first.found, first.to_ask, failures


def _reports(server: Server, run: str, failed: Mapping[str, str | None]) -> list[tuple[str, str]]:
    if not failed:
        return []
    questions = server.want(run, list(failed))
    answers = server.fetch(run, [a for a in failed.values() if a])
    texts = {
        id: str(edge["target"])
        for id, fact in answers.items()
        for edge in _edges(fact)
        if edge["role"] == "report"
    }
    reports = server.fetch(run, list(texts.values()))
    found: list[tuple[str, str]] = []
    for id, answer in failed.items():
        question = questions.get(id)
        parameters = question.parameters if question else {}
        name = str(parameters.get("test") or parameters.get("file") or id)
        text = ""
        match reports.get(texts.get(answer or "", "")):
            case Fact(node={"value": {"text": str(report)}}):
                text = report
        found.append((name, text))
    return found


def _edges(fact: Fact) -> list[Mapping[str, JSON]]:
    match fact.node:
        case {"edges": list(edges)}:
            return [edge for edge in edges if isinstance(edge, dict)]
        case _:
            return []


def _numbered(ids: Sequence[str]) -> dict[str, str]:
    return {f"{number:04x}": target for number, target in enumerate(ids)}
