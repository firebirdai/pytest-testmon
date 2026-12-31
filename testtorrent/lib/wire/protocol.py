"""What the features ask of a server, in the document's own types."""

from collections.abc import Iterator
from typing import TYPE_CHECKING, Protocol

from testtorrent.lib.graph import Node

if TYPE_CHECKING:
    from testtorrent.lib.wire._generated.models import AttemptReceipt, PlanFragment


class Server(Protocol):
    """One run of the server. ``Run`` implements it over HTTP."""

    def open(
        self, root: str, goals: str, environment: str, nodes: dict[str, Node]
    ) -> None: ...

    def ask(self, root: str, names: list[str]) -> dict[str, Node]: ...

    def plan(self) -> tuple[dict[str, "PlanFragment"], str]: ...

    def follow(self, after: str) -> str: ...

    def stream(self, after: str) -> "Iterator[dict[str, str]]": ...

    def start(self, questions: list[str]) -> dict[str, "AttemptReceipt"]: ...

    def report(
        self, evidence: list[tuple[Node, str]], nodes: dict[str, Node]
    ) -> None: ...

    def close(self, outcome: str) -> None: ...

    def cancel(self) -> None: ...
