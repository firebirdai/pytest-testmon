"""Import: what running a module's top-level code consumed.

From graph.md, "Questions":

> The value of an import or a set-up is the hash of what it consumed, so a consumer is asked again exactly when something beneath it changed. An import statement, `importlib.import_module` and an import of a module already loaded all consume that module's import answer.
>
> In an import cycle the inner module consumes the outer module's body and not its unfinished import answer.
"""

from testtorrent.nodes.models import GraphNode, GraphObject
from testtorrent.nodes.name import group, named
from testtorrent.observe.scope import Answered, Scope, Value, answer


def question(module: str) -> GraphObject:
    """Build the import question of one module."""
    value = {
        "rule": "import.python",
        "ruleVersion": "1",
        "phase": "intermediate",
        "parameters": {"module": module},
        "outputs": {"consumed": "digest"},
    }
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": []}))


def imported(module: str, scope: Scope) -> Answered:
    """Answer with what the module's import consumed, once it has run."""
    consumed = group("dependencies", {slot: node.id for slot, node in scope.inputs.items()})
    return answer(question(module), scope, Value("consumed", "digest", consumed[0].id))
