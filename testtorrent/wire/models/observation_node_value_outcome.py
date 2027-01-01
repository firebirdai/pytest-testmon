from enum import Enum


class ObservationNodeValueOutcome(str, Enum):
    FAIL = "fail"
    INCONCLUSIVE = "inconclusive"
    PASS = "pass"
    WITHDRAWN = "withdrawn"

    def __str__(self) -> str:
        return str(self.value)
