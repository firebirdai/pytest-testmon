"""The values units hand each other and the Protocols they are passed."""

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal, Protocol

type JSON = None | bool | int | float | str | Sequence[JSON] | Mapping[str, JSON]
type Outcome = Literal["pass", "fail"]
type State = Literal["discover", "blocked", "runnable", "satisfied", "failed"]
type Disposition = Literal["start", "already answered", "rediscover"]


@dataclass(frozen=True)
class Fact:
    """A node named by its content, as it travels."""

    id: str
    node: Mapping[str, JSON]


@dataclass(frozen=True)
class Question:
    """A question fact: its rule, phase and parameters."""

    id: str
    rule: str
    phase: str
    parameters: Mapping[str, JSON]
    edges: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Listed:
    """One question as a plan page lists it."""

    question: str
    state: State
    answer: str | None = None
    active: bool = False


@dataclass(frozen=True)
class Page:
    """One plan page, at most 1,000 questions."""

    listed: tuple[Listed, ...]
    version: str
    event_cursor: str
    next_cursor: str | None = None
    failed: int = 0
    found: int = 0
    to_ask: int = 0


@dataclass(frozen=True)
class Opened:
    """A run just opened; constant in size."""

    run: str
    root: str
    goals: str
    digest_key: str
    event_cursor: str
    held: int
    new: int


@dataclass(frozen=True)
class HeldNew:
    """What an ensure found held and what was new."""

    held: int
    new: int


@dataclass(frozen=True)
class Started:
    """The receipt of one start."""

    question: str
    attempt: str
    generation: int
    disposition: Disposition


@dataclass(frozen=True)
class Consumption:
    """What establishing one answer read, or why it may not be shared."""

    consumed: tuple[Mapping[str, JSON], ...] = ()
    not_shared: str | None = None


@dataclass(frozen=True)
class Answer:
    """An outcome plus what was consumed to get it."""

    question: str
    outcome: Outcome
    consumption: Consumption
    # Per output name its facts children first, the answer node last.
    outputs: Mapping[str, tuple[Fact, ...]] = field(default_factory=dict)
    report: str | None = None
    covers: Mapping[str, str] = field(default_factory=dict)
    # False for a bind or a split: a handshake, not counted as asked.
    asks: bool = True


@dataclass(frozen=True)
class Piece:
    """The open questions of one test file."""

    file: str
    questions: tuple[Question, ...]


@dataclass(frozen=True)
class Heard:
    """What the feed has said since the last time it was asked."""

    answered: Mapping[str, str] = field(default_factory=dict)
    started: frozenset[str] = frozenset()
    behind: bool = False
    ended: bool = False


@dataclass(frozen=True)
class Receipt:
    """How a peer left and its counts; constant in size."""

    run: str
    ended: Literal["completed", "released"]
    asked: int
    shared: int
    not_shared: Mapping[str, int]


type Land = Callable[[Answer, Started], None]


class Server(Protocol):
    """The run operations a peer and its pick need."""

    def open(self, run: str, root: str, goals: str) -> Opened: ...

    def read(self, run: str, cursor: str | None, limit: int) -> Page: ...

    def want(self, run: str, ids: Sequence[str]) -> Mapping[str, Question]: ...

    def fetch(self, run: str, ids: Sequence[str]) -> Mapping[str, Fact]:
        """Nodes that are not questions, by id."""
        ...

    def start(
        self, run: str, batch: int, items: Sequence[tuple[str, str]]
    ) -> Sequence[Started]:
        """Start (attempt, question) pairs."""
        ...

    def complete(
        self,
        run: str,
        version: str,
        event_cursor: str,
        final_batch: int,
        outcome: Outcome,
    ) -> bool:
        """False when the server refuses."""
        ...

    def release(self, run: str) -> None: ...


class Feed(Protocol):
    def heard(self) -> Heard: ...

    def follow(self, event_cursor: str) -> None:
        """Go on from a newer cursor."""
        ...


class Picking(Protocol):
    def choose(
        self, page: Page, facts: Mapping[str, Question], busy: Collection[str]
    ) -> Piece | None: ...

    def announce(self, questions: Sequence[str]) -> list[Started]: ...


class Answering(Protocol):
    def piece(self, file: str, started: Sequence[Started], land: Land) -> None: ...

    def close(self, land: Land) -> None: ...


class Binding(Protocol):
    def answer(self, page: Page) -> list[Answer]: ...


class Reporting(Protocol):
    def land(self, answer: Answer, started: Started) -> None: ...

    def flush(self) -> None: ...

    def hear(self, answered: Mapping[str, str]) -> None:
        """Compare what peers answered with what this peer asked."""
        ...

    def counts(self) -> "Counts": ...


@dataclass(frozen=True)
class Counts:
    """Asked, shared, not shared by reason and report batches sent; constant in size."""

    asked: int = 0
    shared: int = 0
    not_shared: Mapping[str, int] = field(default_factory=dict)
    final_batch: int = 0
    failed: int = 0
