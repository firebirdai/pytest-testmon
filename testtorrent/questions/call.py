"""Call: passed, failed or skipped, and what the body consumed and requested.

From graph.md, "Fixtures":

> **A call is answered before its test.** The call's answer is published when the call ends.
>
> The edges order and judge; they do not decide reuse, so the call also depends on `answer:<set-up question>`.

From graph.md, "What the shape buys":

> **The report travels with the verdict.** A failed test answered earlier shows the same report a person would have seen.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256
from typing import Literal

from testtorrent.nodes.models import GraphEdge, GraphNode, GraphObject
from testtorrent.nodes.name import named
from testtorrent.observe.scope import Answered, Scope, Value, answer


def question(test: str, set_ups: Mapping[str, str]) -> GraphObject:
    """Build a test's call question with an edge to each set-up it requires."""
    value = {
        "rule": "call.pytest",
        "ruleVersion": "1",
        "phase": "body",
        "parameters": {"test": test},
        "outputs": {"verdict": "verdict"},
    }
    edges = [{"role": f"requires:{role}", "target": target} for role, target in sorted(set_ups.items())]
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": edges}))


def call(
    test: str,
    outcome: Literal["passed", "failed", "skipped"],
    report: str | None,
    scope: Scope,
    set_ups: Mapping[str, str],
    requested: Mapping[str, GraphObject],
) -> Answered:
    """Answer with the verdict, the report and, by `setup:<fixture>@<site>` role, what was requested while the body ran."""
    printed: tuple[GraphObject, ...] = ()
    if report is not None:
        short = report.encode()[:65536].decode(errors="ignore")
        printed = (named(GraphNode.from_dict({"kind": "text", "value": {"text": short}, "edges": []})),)
    digest = sha256(json.dumps(outcome).encode()).hexdigest()
    value = Value("verdict", "verdict", digest, printed, outcome == "failed")
    answered = answer(question(test, set_ups), scope, value)
    edges = tuple(
        GraphEdge.from_dict({"role": f"requires:{role}", "target": node.id})
        for role, node in sorted(requested.items())
    )
    return replace(answered, nodes=(*answered.nodes, *requested.values()), edges=edges)
