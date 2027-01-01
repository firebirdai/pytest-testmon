"""Ask the bind question for every name this run must bind.

From conversation.md, "When names must be bound":

> A run whose goals depend on `env:` or `package:` names, on left-out files, or on paths under a left-out directory asks twice.
>
> The run fetches the listed question nodes by exchange to learn their slots, reads each value, starts them in one batch, sends and records their answers in one batch, as under Work, and asks again.
"""

import json
from collections.abc import Sequence
from pathlib import Path
from uuid import uuid4

from testtorrent.nodes.models import AttemptBatch
from testtorrent.observe.scope import observation
from testtorrent.questions import bind
from testtorrent.revision import TOOL_WRITTEN
from testtorrent.swarm.session import Session
from testtorrent.swarm.store import Store

# A batch holds at most this many items.
BATCH = 1000


class RunBinds:
    """The bind answers of one run, made through its session."""

    def __init__(self, session: Session, store: Store, directory: Path) -> None:
        """Bind what one directory's run sees, through its session."""
        self._session = session
        self._store = store
        self._directory = directory
        self._answers: dict[str, tuple[str, str]] = {}

    def answered(self, slot: str) -> tuple[str, str] | None:
        """Give the bind question of a name and the digest this run answered, None when it cannot."""
        self.bind([slot])
        return self._answers.get(slot)

    def count(self) -> int:
        """Count the names this run bound."""
        return len(self._answers)

    def slots(self) -> frozenset[str]:
        """Name what this run bound."""
        return frozenset(self._answers)

    def bind(self, slots: Sequence[str]) -> bool:
        """Answer in one batch the names this run has not bound yet; say whether there were any."""
        key = self._session.digest_key
        new = [slot for slot in dict.fromkeys(slots) if slot not in self._answers]
        if key is None or not new:
            return False
        for start in range(0, len(new), BATCH):
            self._bind(new[start : start + BATCH], key)
        return True

    def bind_listed(self, questions: Sequence[str]) -> bool:
        """Learn the slots of the bind questions the plan lists and answer them."""
        slots: list[str] = []
        for listed in self._session.fetch_each(questions):
            value = json.loads(listed.node.to_json())["value"]
            if value.get("rule") == "bind.process":
                slots.append(value["parameters"]["slot"])
        return self.bind(slots)

    def _bind(self, slots: Sequence[str], key: bytes) -> None:
        """Start the questions of one batch, send their answers and record them."""
        made = [bind.bind(slot, key, self._directory, TOOL_WRITTEN) for slot in slots]
        # A name first read while a test runs is not in the plan: its question travels before its start.
        unknown = [one.question for one in made if not self._session.holds(one.question.id)]
        if unknown:
            self._session.pin(unknown)
        batch = {"items": [{"attempt": str(uuid4()), "question": one.question.id} for one in made]}
        receipts = [receipt.to_dict() for receipt in self._session.start(AttemptBatch.from_dict(batch))]
        observations = [
            observation(one, item["attempt"], receipt["generation"])
            for one, item, receipt in zip(made, batch["items"], receipts)
        ]
        nodes = [node for one in made for node in one.nodes]
        sent = [node for one, seen in zip(made, observations) for node in (one.answer, seen)]
        self._store.publish_all(nodes, observations, sent)
        for slot, one in zip(slots, made):
            self._answers[slot] = (one.question.id, one.answer.node.to_dict()["value"]["digest"])
