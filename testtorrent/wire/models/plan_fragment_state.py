from enum import Enum


class PlanFragmentState(str, Enum):
    BLOCKED = "blocked"
    DISCOVER = "discover"
    FAILED = "failed"
    RUNNABLE = "runnable"
    SATISFIED = "satisfied"

    def __str__(self) -> str:
        return str(self.value)
