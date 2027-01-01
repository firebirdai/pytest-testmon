"""What the parts ask of each other while an answer is made.

From graph.md, "What the code looks like":

> **One way to make an answer.** `answer(question, scope, value)`. A scope is opened for one question and closed when its computation ends. Reads land in the innermost open scope. A question computed inside another appears in the outer scope as one dependency on its answer. No code assembles a dependency list.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from testtorrent.nodes.models import GraphObject
from testtorrent.observe.scope import Answered, Scope


class NotShared(Exception):
    """A name this run cannot vouch for, so no answer that read it is published."""


class Changed(NotShared):
    """A file holds other bytes than the run's root holds for it."""


class Binds(Protocol):
    """The bind answers of one run."""

    def answered(self, slot: str) -> tuple[str, str] | None:
        """Give the bind question of a name and the digest this run answered, None when it cannot."""
        ...

    def count(self) -> int:
        """Count the names this run bound."""
        ...


class Names(Protocol):
    """Every name a question can consume, each with what this run holds for it."""

    directory: Path

    def consume(self, scope: Scope, slot: str) -> None:
        """Record a `file:`, `listing:`, `env:` or `package:` name; raise NotShared."""
        ...

    def content(self, path: str) -> bytes:
        """Give the bytes of a held file, as the root holds them; raise NotShared."""
        ...


class Publisher(Protocol):
    """A shared run, as far as making and publishing answers needs it."""

    @property
    def names(self) -> Names:
        """Give the names of this run."""
        ...

    def publish(self, answered: Answered, reachable: Sequence[GraphObject] = ()) -> str:
        """Publish one answer at once and give the name of its observation."""
        ...
