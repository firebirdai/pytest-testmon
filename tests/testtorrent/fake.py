"""A ``Server`` that answers in the document's shapes and knows none of its rules."""

from uuid import uuid4

from testtorrent.lib.wire._generated.models import AttemptReceipt, AttemptReceipt1


class FakeServer:
    def __init__(self):
        self.reported = []

    def start(self, questions) -> dict[str, AttemptReceipt]:
        return {
            question: AttemptReceipt1(
                attempt=str(uuid4()), disposition="start", generation=1
            )
            for question in questions
        }

    def report(self, evidence, nodes) -> None:
        self.reported += evidence
