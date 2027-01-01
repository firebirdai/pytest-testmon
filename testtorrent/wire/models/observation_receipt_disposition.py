from enum import Enum


class ObservationReceiptDisposition(str, Enum):
    APPLIED = "applied"
    REDISCOVER = "rediscover"
    SUPERSEDED = "superseded"

    def __str__(self) -> str:
        return str(self.value)
