from enum import Enum


class RunReceiptState(str, Enum):
    ACTIVE = "active"
    CANCELLED = "cancelled"
    FINISHED = "finished"
    SYNCING = "syncing"

    def __str__(self) -> str:
        return str(self.value)
