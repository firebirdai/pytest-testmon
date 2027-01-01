"""Clean up: passed or failed, and which calls that judges.

From graph.md, "Fixtures":

> **What a clean-up answer covers.** A clean-up is a question with `phase: cleanup`. Its observation carries one edge `covers` to a group whose roles are the call questions it ran after, each leading to the observation of that call it judged. Only the run that made a call observation cleans up after it.
"""

import json
from collections.abc import Mapping
from dataclasses import replace
from hashlib import sha256

from testtorrent.nodes.models import GraphEdge, GraphNode, GraphObject
from testtorrent.nodes.name import group, named
from testtorrent.observe.scope import Answered, Scope, Value, answer


def question(fixture: str, site: str, parameters: Mapping[str, str]) -> GraphObject:
    """Build the clean-up question of a fixture."""
    value = {
        "rule": "cleanup.pytest",
        "ruleVersion": "1",
        "phase": "cleanup",
        "parameters": {"fixture": fixture, "fixturePolicy": "pure", "site": site, "parameters": dict(parameters)},
        "outputs": {"verdict": "verdict"},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": []}))


def clean_up(
    fixture: str,
    site: str,
    parameters: Mapping[str, str],
    failed: bool,
    report: str | None,
    covers: Mapping[str, str],
    scope: Scope,
) -> Answered:
    """Answer with the verdict, covering each call question's observation it ran after."""
    printed: tuple[GraphObject, ...] = ()
    if report is not None:
        short = report.encode()[:65536].decode(errors="ignore")
        printed = (named(GraphNode.from_dict({"kind": "text", "value": {"text": short}, "edges": []})),)
    digest = sha256(json.dumps("failed" if failed else "passed").encode()).hexdigest()
    value = Value("verdict", "verdict", digest, printed, failed)
    answered = answer(question(fixture, site, parameters), scope, value)
    judged = group("covers", covers)
    edge = GraphEdge.from_dict({"role": "covers", "target": judged[0].id})
    return replace(answered, nodes=(*answered.nodes, *judged), edges=(edge,))
