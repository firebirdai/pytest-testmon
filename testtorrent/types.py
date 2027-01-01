"""The values units hand each other."""

from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Consumption:
    """What establishing one answer read, or why it may not be shared."""

    consumed: tuple[Mapping[str, str], ...] = ()
    not_shared: str | None = None
    # Files some read of which was not the importer's or a tool's: their content is consumed.
    data: frozenset[str] = frozenset()
    # When the watch began, by the clock that stamps files.
    started: int = 0
    # What the run itself created, wrote, renamed or removed in the tree.
    wrote: tuple[str, ...] = ()
    # Of those, the names that were not there before.
    made: tuple[str, ...] = ()
