from enum import Enum


class InputNodeValuePresence(str, Enum):
    ABSENT = "absent"
    PRESENT = "present"
    WITHHELD = "withheld"

    def __str__(self) -> str:
        return str(self.value)
