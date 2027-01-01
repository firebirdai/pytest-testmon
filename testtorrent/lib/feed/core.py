"""Which questions peers have started, from ``activity`` events."""

import json
from datetime import datetime
from time import time


class Starts:
    def __init__(self):
        self.cursor = ""
        self.expiry: dict[str, float] = {}

    def read(self, text: str) -> None:
        # A block is applied only once its closing blank line has arrived.
        for block in text.split("\n\n")[:-1]:
            fields = dict(
                line.split(": ", 1) for line in block.splitlines() if ": " in line
            )
            self.cursor = fields.get("id", self.cursor)
            if fields.get("event") == "activity":
                data = json.loads(fields["data"])
                when = datetime.fromisoformat(data["expiresAt"].replace("Z", "+00:00"))
                self.expiry[data["question"]] = when.timestamp()

    def started(self, question: str) -> bool:
        return self.expiry.get(question, 0) > time()
