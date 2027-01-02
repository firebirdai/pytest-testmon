from enum import StrEnum


class Answer(StrEnum):
    FAILED = "failed"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    UNKNOWN = "unknown"

    def __str__(self) -> str:
        return str(self.value)
