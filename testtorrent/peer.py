"""A peer's life: join, bind, read each page once, hear haves, pick, answer, leave or release."""

from collections.abc import Callable
from dataclasses import dataclass, replace

from testtorrent.pick import still_to_ask
from testtorrent.types import (
    Answer,
    Answering,
    Binding,
    Feed,
    Heard,
    Opened,
    Page,
    Picking,
    Question,
    Receipt,
    Reporting,
    Server,
    Started,
)

_PAGE = 1000


@dataclass(frozen=True)
class Tools:
    """What a peer works with once its run is open."""

    feed: Feed
    pick: Picking
    answering: Answering
    outside: Binding
    report: Reporting


@dataclass(frozen=True)
class Parts:
    server: Server
    run: str
    root: str
    goals: str
    equip: Callable[[Opened], Tools]


def run_peer(parts: Parts) -> Receipt:
    """One peer from join to leave; returns how it left and its counts."""
    opened = parts.server.open(parts.run, parts.root, parts.goals)
    return _Peer(parts, parts.equip(opened)).live()


class _Peer:
    """Holds one page, its question facts, one discovery's findings and the ids it asked (32 bytes each)."""

    def __init__(self, parts: Parts, tools: Tools) -> None:
        self._server = parts.server
        self._run = parts.run
        self._tools = tools
        self._asked: set[str] = set()
        self._found: list[Question] = []
        self._following = False

    def live(self) -> Receipt:
        cursor: str | None = None
        worked = False
        while True:
            page = self._server.read(self._run, cursor, _PAGE)
            if not self._following:
                self._tools.feed.follow(page.event_cursor)
                self._following = True
            if self._bind(page):
                cursor, worked = None, False
                continue
            worked = self._work(page) or worked
            cursor = page.next_cursor
            if cursor is None:
                if not worked:
                    return self._leave()
                worked = False

    def _land(self, answer: Answer, started: Started) -> None:
        self._tools.report.land(answer, started)
        # A discovery's questions are the next pieces.
        for facts in answer.outputs.values():
            for fact in facts:
                if fact.node.get("kind") == "question":
                    self._found.append(_question(fact.id, fact.node))

    def _bind(self, page: Page) -> bool:
        answers = [
            a for a in self._tools.outside.answer(page) if a.question not in self._asked
        ]
        if not answers:
            return False
        by_question = {a.question: a for a in answers}
        self._asked.update(by_question)
        for started in self._tools.pick.announce(list(by_question)):
            self._tools.report.land(by_question[started.question], started)
        self._tools.report.flush()
        return True

    def _work(self, page: Page) -> bool:
        left = {x.question: x for x in page.listed if x.question not in self._asked}
        if not left:
            return False
        facts = dict(self._server.want(self._run, list(left)))
        busy = {x.question for x in left.values() if x.active}
        worked = False
        while True:
            heard = self._hear()
            busy |= heard.started & left.keys()
            for question in heard.answered:
                left.pop(question, None)
            piece = self._tools.pick.choose(
                replace(page, listed=tuple(left.values())), facts, busy
            )
            if piece is None:
                return worked
            worked = True
            ids = [q.id for q in piece.questions]
            self._answer(piece.file, still_to_ask(self._tools.pick.announce(ids), left))
            for question in ids:
                left.pop(question, None)
            self._discovered()

    def _discovered(self) -> None:
        while self._found:
            found, self._found = self._found, []
            files: dict[str, list[str]] = {}
            for question in found:
                if question.id not in self._asked:
                    files.setdefault(str(question.parameters["file"]), []).append(
                        question.id
                    )
            for file, ids in files.items():
                self._answer(file, still_to_ask(self._tools.pick.announce(ids), {}))

    def _answer(self, file: str, started: list[Started]) -> None:
        if not started:
            return
        self._asked.update(s.question for s in started)
        self._tools.answering.piece(file, started, self._land)

    def _hear(self) -> Heard:
        heard = self._tools.feed.heard()
        self._tools.report.hear(heard.answered)
        if heard.behind:
            # A new cursor from a page of one; no page is read again to refresh.
            self._tools.feed.follow(self._server.read(self._run, None, 1).event_cursor)
        return heard

    def _leave(self) -> Receipt:
        self._tools.answering.close(self._land)
        self._tools.report.flush()
        counts = self._tools.report.counts()
        completed = self._complete(counts.final_batch, counts.failed)
        if not completed:
            self._server.release(self._run)
        return Receipt(
            run=self._run,
            ended="completed" if completed else "released",
            asked=counts.asked,
            shared=counts.shared,
            not_shared=counts.not_shared,
        )

    def _complete(self, final_batch: int, failed: int) -> bool:
        """Sent again only when a peer changed the plan meanwhile."""
        version: str | None = None
        while True:
            page = self._server.read(self._run, None, 1)
            if page.version == version:
                return False
            version = page.version
            outcome = "fail" if failed or page.failed else "pass"
            if self._server.complete(
                self._run, version, page.event_cursor, final_batch, outcome
            ):
                return True


def _question(id: str, node: object) -> Question:
    match node:
        case {
            "value": {
                "rule": str(rule),
                "phase": str(phase),
                "parameters": dict(parameters),
            }
        }:
            return Question(id, rule, phase, parameters)
        case _:
            raise ValueError(f"not a question fact: {id}")
