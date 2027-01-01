"""What answering needs of pytest; `pytest_side` provides it."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from testtorrent.types import JSON


@dataclass(frozen=True)
class Collected:
    """One file's tests as pytest's node ids, or why it could not be collected."""

    tests: tuple[str, ...] = ()
    failure: str | None = None


@dataclass(frozen=True)
class Phase:
    when: Literal["setup", "call", "teardown"]
    outcome: Literal["passed", "failed", "skipped"]
    report: str | None = None


@dataclass(frozen=True)
class Ran:
    """One test run: its phases and pytest's serializable reports."""

    phases: tuple[Phase, ...]
    reports: tuple[Mapping[str, JSON], ...] = ()


class PytestSide(Protocol):
    def collect(self, file: str) -> Collected:
        """Import and collect one file through pytest's collection hooks."""
        ...

    def run(self, test: str) -> Ran:
        """Set up, call and tear down one collected test by pytest's runtest protocol."""
        ...

    def show(self, ran: Ran) -> None:
        """Hand the test's own reports to pytest in the peer."""
        ...
