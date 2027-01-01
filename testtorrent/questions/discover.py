"""Discover: every test a file contains.

From graph.md, "What the code looks like":

> Discovery is handed a path. It cannot see the run's filters, because they are not passed to it.

From conversation.md, "Questions":

> Discovery outputs `goals`, because the server adds a file's tests to a run's plan only from a discovery's `goals` group.
"""

from collections.abc import Sequence

from testtorrent.nodes.models import GraphObject
from testtorrent.observe.scope import Answered, Scope
import json
from hashlib import sha256

from testtorrent.nodes.models import GraphNode
from testtorrent.nodes.name import named
from testtorrent.nodes.name import group
from testtorrent.observe.scope import Value, answer


def question(path: str) -> GraphObject:
    """Build the discovery question of a test file."""
    value = {
        "rule": "discover.pytest",
        "ruleVersion": "1",
        "phase": "discovery",
        "parameters": {"path": path},
        "outputs": {"goals": "question-group"},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": []}))


def discover(path: str, tests: Sequence[GraphObject], scope: Scope) -> Answered:
    """Answer with the test questions of everything pytest collected from the file."""
    asked = {json.loads(test.node.to_json())["value"]["parameters"]["test"]: test.id for test in tests}
    goals = group("goals", {name.partition("::")[2]: target for name, target in asked.items()})
    value = Value("goals", "question-group", goals[0].id, (*goals, *tests))
    return answer(question(path), scope, value)
