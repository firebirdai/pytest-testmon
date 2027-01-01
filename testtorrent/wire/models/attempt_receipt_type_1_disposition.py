from enum import Enum


class AttemptReceiptType1Disposition(str, Enum):
    ALREADY_ANSWERED = "already answered"
    REDISCOVER = "rediscover"

    def __str__(self) -> str:
        return str(self.value)
