"""Test: the verdict, composed by the server from what the test requires.

From graph.md, "Fixtures":

> A test requires the set-up and the clean-up of every fixture it requested, at every scope (function, class, module, package and session), whether it named the fixture, another fixture did, or the fixture is automatic.

From graph.md, "Questions":

> | **Test** | a test's id | the verdict a person sees, derived by the server from what the test requires; no run answers it | its call answer and the set-up and clean-up answers of every fixture it requested, at every scope |
"""

from collections.abc import Mapping

from testtorrent.nodes.models import GraphObject
from testtorrent.nodes.models import GraphNode
from testtorrent.nodes.name import named


def question(test: str, requires: Mapping[str, str]) -> GraphObject:
    """Build a test's question with an edge to its call and to each set-up and clean-up."""
    value = {
        "rule": "test.pytest",
        "ruleVersion": "1",
        "phase": "aggregate",
        "parameters": {"test": test},
        "outputs": {},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": [{"role": f"requires:{role}", "target": target} for role, target in sorted(requires.items())]}))
