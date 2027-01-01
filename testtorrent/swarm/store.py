"""Three verbs: is this answered, publish this answer, what is left.

From graph.md, "What the code looks like":

> The core speaks to a store of three verbs: is this answered, publish this answer, what is left.

From graph.md, "Principles":

> **Prove once, publish at once.** A complete answer is published the moment it exists and serves every run that asks.
"""

import json
from collections.abc import Sequence

from testtorrent.nodes.models import (
    GraphObject,
    ObservationBatch,
    ObservationReceipt,
    PlanFragment,
    PlanSnapshot,
)
from testtorrent.swarm.session import Session


class Store:
    """The answers, as one run sees them."""

    def __init__(self, session: Session) -> None:
        """Speak through one run's session."""
        self._session = session

    def answered(self, question: str) -> PlanFragment | None:
        """Give the standing answer of a question, None when it is left."""
        for change in self._pages(state=None).changes.data:
            listed = change.to_dict()
            if listed["type"] == "upsert" and listed["question"] == question and listed["fragment"].get("answer"):
                return PlanFragment.from_dict(listed["fragment"])
        return None

    def publish(self, nodes: Sequence[GraphObject], observation: GraphObject) -> ObservationReceipt:
        """Send an answer's nodes and record its observation at once."""
        return self.publish_all(nodes, [observation])[0]

    def publish_all(
        self,
        nodes: Sequence[GraphObject],
        observations: Sequence[GraphObject],
        unasked: Sequence[GraphObject] = (),
    ) -> Sequence[ObservationReceipt]:
        """Send several answers' nodes, `unasked` ones at once, and record them in one batch."""
        self._session.pin((*nodes, *observations), unasked)
        items = []
        for observation in observations:
            about = json.loads(observation.node.to_json())
            items.append(
                {
                    "attempt": about["value"]["attempt"],
                    "generation": about["value"]["generation"],
                    "question": next(edge["target"] for edge in about["edges"] if edge["role"] == "question"),
                    "evidence": observation.id,
                }
            )
        return self._session.report(ObservationBatch.from_dict({"items": items})).data

    def left(self) -> PlanSnapshot:
        """Give what is left and what failed, with the counts of the rest."""
        return self._pages(state="remaining")

    def _pages(self, state: str | None) -> PlanSnapshot:
        """Read every page of the plan."""
        page = self._session.read(state=state)
        cursor = page.changes.meta.next_cursor
        while cursor is not None:
            more = self._session.read(cursor, state=state)
            page.changes.data.extend(more.changes.data)
            cursor = more.changes.meta.next_cursor
        return page
