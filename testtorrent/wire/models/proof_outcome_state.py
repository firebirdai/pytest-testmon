from enum import Enum


class ProofOutcomeState(str, Enum):
    CERTIFIED = "certified"
    CLAIMED = "claimed"
    JOINED = "joined"
    REUSED = "reused"
    SPECULATIVE = "speculative"

    def __str__(self) -> str:
        return str(self.value)
