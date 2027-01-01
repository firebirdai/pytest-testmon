"""Which piece next: a random file nobody is on, finished before another; endgame when all are started."""

import random
import uuid
from collections.abc import Collection, Mapping, Sequence

from testtorrent.types import Listed, Page, Piece, Question, Server, Started

_RULES = ("testtorrent.discover", "testtorrent.setup", "testtorrent.call")
_OPEN = ("runnable", "discover")


class Pick:
    """Holds the run id and the next batch number: constant."""

    def __init__(self, server: Server, run: str, rng: random.Random) -> None:
        self._server = server
        self._run = run
        self._rng = rng
        self._batch = 0

    def choose(
        self, page: Page, facts: Mapping[str, Question], busy: Collection[str]
    ) -> Piece | None:
        """One file's open questions; answered calls awaiting a clean-up come last."""
        unasked: dict[str, list[Question]] = {}
        uncovered: dict[str, list[Question]] = {}
        for listed in page.listed:
            question = facts.get(listed.question)
            if (
                listed.state not in _OPEN
                or question is None
                or question.rule not in _RULES
            ):
                continue
            files = unasked if listed.answer is None else uncovered
            files.setdefault(str(question.parameters["file"]), []).append(question)
        tiers = (
            [f for f, qs in unasked.items() if not any(q.id in busy for q in qs)],
            [f for f, qs in unasked.items() if not all(q.id in busy for q in qs)],
            list(unasked),
        )
        for files in tiers:
            if files:
                file = self._rng.choice(files)
                return Piece(file, tuple(unasked[file]))
        if uncovered:
            file = self._rng.choice(list(uncovered))
            return Piece(file, tuple(uncovered[file]))
        return None

    def announce(self, questions: Sequence[str]) -> list[Started]:
        """Start each question about to be asked, at most 1,000 to a batch."""
        started: list[Started] = []
        for first in range(0, len(questions), 1000):
            pairs = [(str(uuid.uuid4()), q) for q in questions[first : first + 1000]]
            self._batch += 1
            started.extend(self._server.start(self._run, self._batch, pairs))
        return started


def still_to_ask(
    started: Sequence[Started], listed: Mapping[str, Listed]
) -> list[Started]:
    """Drop `already answered`, unless the plan lists an answer no clean-up covers."""
    return [
        s
        for s in started
        if s.disposition != "already answered"
        or (s.question in listed and listed[s.question].answer is not None)
    ]
