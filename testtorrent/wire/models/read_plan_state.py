from enum import Enum


class ReadPlanState(str, Enum):
    REMAINING = "remaining"

    def __str__(self) -> str:
        return str(self.value)
