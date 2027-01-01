"""Set up: passed or failed, and what a fixture's set-up consumed.

From graph.md, "Fixtures":

> **A live resource is made and released together.** Set-up and clean-up run whenever any call under the fixture runs.
>
> **A failed set-up** is an answer with its report. When a fixture's set-up fails, the tests that require it are not run, are reported failed and show the set-up's report.
"""

from collections.abc import Mapping

from testtorrent.nodes.models import GraphNode, GraphObject
from testtorrent.nodes.name import group, named
from testtorrent.observe.scope import Answered, Scope, Value, answer


def question(fixture: str, site: str, parameters: Mapping[str, str]) -> GraphObject:
    """Build the set-up question of a fixture, named by name and definition site."""
    value = {
        "rule": "setup.pytest",
        "ruleVersion": "1",
        "phase": "setup",
        "parameters": {"fixture": fixture, "fixturePolicy": "pure", "site": site, "parameters": dict(parameters)},
        "outputs": {"consumed": "digest"},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": []}))


def set_up(
    fixture: str,
    site: str,
    parameters: Mapping[str, str],
    failed: bool,
    report: str | None,
    scope: Scope,
) -> Answered:
    """Answer with what the set-up consumed, and its report when it failed."""
    printed: tuple[GraphObject, ...] = ()
    if report is not None:
        short = report.encode()[:65536].decode(errors="ignore")
        printed = (named(GraphNode.from_dict({"kind": "text", "value": {"text": short}, "edges": []})),)
    consumed = group("dependencies", {slot: node.id for slot, node in scope.inputs.items()})[0].id
    value = Value("consumed", "digest", consumed, printed, failed)
    return answer(question(fixture, site, parameters), scope, value)
