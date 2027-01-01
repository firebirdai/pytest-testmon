"""What answering needs of pytest; `pytest_side` provides it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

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


@runtime_checkable
class HoldingSide(PytestSide, Protocol):
    """A side that can set up above one call, so that forks share it.

    A set-up that leaves a connection or a thread is torn down at once and left to each call.
    After any of these, `run` leaves what is held standing.
    """

    def session_setups(self, tests: Sequence[str]) -> tuple[str, ...]:
        """After collect: the session set-ups of these tests that a holder can establish."""
        ...

    def hold(self, setups: Sequence[str]) -> None:
        """In the holder, which has collected no file: establish these session set-ups."""
        ...

    def hold_file(self, tests: Sequence[str]) -> None:
        """In a piece holder: establish the file-level set-ups of these tests."""
        ...

    def release_file(self) -> Ran:
        """Clean up what `hold_file` established, and nothing inherited."""
        ...

    def release(self) -> Ran:
        """In the holder: clean up what `hold` established."""
        ...
