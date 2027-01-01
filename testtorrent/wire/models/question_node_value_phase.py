from enum import Enum


class QuestionNodeValuePhase(str, Enum):
    AGGREGATE = "aggregate"
    BODY = "body"
    CLEANUP = "cleanup"
    DISCOVERY = "discovery"
    INTERMEDIATE = "intermediate"
    SETUP = "setup"

    def __str__(self) -> str:
        return str(self.value)
