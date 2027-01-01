"""One recording scope per question, and the only way to make an answer.

From graph.md, "What the code looks like":

> **One way to make an answer.** `answer(question, scope, value)`. A scope is opened for one question and closed when its computation ends. Reads land in the innermost open scope. A question computed inside another appears in the outer scope as one dependency on its answer. No code assembles a dependency list.
>
> **No state outlives a question** except the answers themselves.
"""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from testtorrent.nodes.models import GraphEdge, GraphNode, GraphObject
from testtorrent.nodes.name import group, input_node, named


@dataclass(frozen=True)
class Value:
    """What an answer holds: one typed output, its nodes and whether it failed."""

    output: str
    type: str
    digest: str
    nodes: tuple[GraphObject, ...] = ()
    failed: bool = False


@dataclass(frozen=True)
class Answered:
    """A question with its answer and the dependencies consumed to compute it."""

    question: GraphObject
    answer: GraphObject
    dependencies: GraphObject
    nodes: tuple[GraphObject, ...]
    edges: tuple[GraphEdge, ...]
    failed: bool


class Scope:
    """The record of one question while it is computed."""

    def __init__(self, question: GraphObject | None = None) -> None:
        """Start with nothing read."""
        self.question = question
        self.inputs: dict[str, GraphObject] = {}
        # Files: how often each was opened, and how many of those opens a reader by key accounts for.
        self.opened: Counter[str] = Counter()
        self.keyed: Counter[str] = Counter()
        self.keys: set[tuple[str, str]] = set()
        self.tables: set[tuple[str, str]] = set()
        self.listed: set[str] = set()
        self.environment: set[str] = set()
        self.packages: set[str] = set()
        self.executed: set[tuple[str, str]] = set()
        self.imported: set[str] = set()

    def consumed(self, slot: str, digest: str | None) -> None:
        """Record a name that was read, absent when it has no digest."""
        self.inputs[slot] = input_node(slot, digest)

    def depends(self, question: str, digest: str) -> None:
        """Record, as one dependency, an answer a peer gave; `answer` records the ones computed here."""
        self.consumed(f"answer:{question}", digest)

    def merge(self, other: "Scope") -> None:
        """Take over everything another scope recorded."""
        self.inputs.update(other.inputs)
        self.opened.update(other.opened)
        self.keyed.update(other.keyed)
        self.keys |= other.keys
        self.tables |= other.tables
        self.listed |= other.listed
        self.environment |= other.environment
        self.packages |= other.packages
        self.executed |= other.executed
        self.imported |= other.imported


# A stack, not a context variable: a thread a test starts reads for that test.
_OPEN: list[Scope] = []
_OUTSIDE = Scope()


def push(scope: Scope) -> None:
    """Make a scope the innermost one."""
    _OPEN.append(scope)


def pop(scope: Scope) -> None:
    """Close a scope that was pushed."""
    for index in range(len(_OPEN) - 1, -1, -1):
        if _OPEN[index] is scope:
            del _OPEN[index]
            return


@contextmanager
def open_scope(question: GraphObject | None) -> Iterator[Scope]:
    """Open the scope of one question and close it when its computation ends."""
    scope = Scope(question)
    push(scope)
    try:
        yield scope
    finally:
        pop(scope)


def current() -> Scope | None:
    """Give the innermost open scope, where reads land."""
    return _OPEN[-1] if _OPEN else None


def sink() -> Scope:
    """Give where a read lands: the innermost open scope, or the one of reads made while none is open."""
    return _OPEN[-1] if _OPEN else _OUTSIDE


def outside() -> Scope:
    """Give the scope of the reads made while no question is open."""
    return _OUTSIDE


def answer(question: GraphObject, scope: Scope, value: Value) -> Answered:
    """Make an answer from what the scope recorded, and record it in the scope outside."""
    made = group("dependencies", {slot: node.id for slot, node in scope.inputs.items()})
    edges: list[dict[str, str]] = []
    if value.nodes:
        role = "value" if value.output in ("names", "goals") else "report"
        edges = [{"role": role, "target": value.nodes[0].id}]
    about = {"output": value.output, "type": value.type, "digest": value.digest}
    answered = named(GraphNode.from_dict({"kind": "answer", "value": about, "edges": edges}))
    nodes = (question, answered, *made, *scope.inputs.values(), *value.nodes)
    enclosing = current()
    if enclosing is not None and enclosing is not scope:
        enclosing.depends(question.id, value.digest)
    return Answered(question, answered, made[0], nodes, (), value.failed)


def observation(answered: Answered, attempt: str, generation: int) -> GraphObject:
    """Build the observation that reports an answer for one started attempt."""
    about = {"attempt": attempt, "generation": generation, "outcome": "fail" if answered.failed else "pass"}
    output = answered.answer.node.to_dict()["value"]["output"]
    edges = [
        {"role": "dependencies", "target": answered.dependencies.id},
        {"role": f"output:{output}", "target": answered.answer.id},
        {"role": "question", "target": answered.question.id},
        *({"role": edge.role, "target": edge.target} for edge in answered.edges),
    ]
    edges.sort(key=lambda edge: edge["role"])
    return named(GraphNode.from_dict({"kind": "observation", "value": about, "edges": edges}))
