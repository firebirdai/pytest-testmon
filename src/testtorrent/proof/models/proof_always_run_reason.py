from enum import StrEnum


class ProofAlwaysRunReason(StrEnum):
    DIRECTORY_LISTING = "directory_listing"
    EXECUTABLE = "executable"

    def __str__(self) -> str:
        return str(self.value)
