"""A node's name, computed one way, and the two shapes every part builds.

From conversation.md, "Nodes":

> A node is named by the SHA-256 of the UTF-8 text `proof-graph-v1`, a zero byte, then the node's RFC 8785 canonical JSON. Edge roles are unique and sorted.
"""

from collections.abc import Mapping

from testtorrent.nodes.models import GraphNode, GraphObject
import json
from hashlib import sha256


def name(node: GraphNode) -> str:
    """Name a node exactly as the server does."""
    text = json.dumps(json.loads(node.to_json()), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return sha256(b"proof-graph-v1\0" + text.encode()).hexdigest()


def named(node: GraphNode) -> GraphObject:
    """Pair a node with its name."""
    return GraphObject(id=name(node), node=node)


# The input types that differ from the slot's own prefix.
_TYPES = {"answer": "name-answer", "listing": "directory"}


def _type(slot: str) -> str:
    """Give the type of the input that holds a slot."""
    prefix = slot.partition(":")[0]
    return _TYPES.get(prefix, prefix)


def input_node(slot: str, digest: str | None) -> GraphObject:
    """Build the input of one name, absent when it has no digest."""
    value: dict[str, str] = {"slot": slot, "type": _type(slot), "presence": "present"}
    if digest is None:
        value["presence"] = "absent"
    else:
        value["digest"] = digest
    return named(GraphNode.from_dict({"kind": "input", "value": value, "edges": []}))


def named_only(slot: str) -> GraphObject:
    """Build the input of a left-out path, which is named and whose content is not held."""
    value = {"slot": slot, "type": _type(slot), "presence": "withheld"}
    return named(GraphNode.from_dict({"kind": "input", "value": value, "edges": []}))


def group(purpose: str, members: Mapping[str, str]) -> tuple[GraphObject, ...]:
    """Build a group, paged when it is large, with the group itself first."""
    return _paged(purpose, {role: (role, target) for role, target in members.items()}, 0)


def _paged(purpose: str, members: Mapping[str, tuple[str, str]], depth: int) -> tuple[GraphObject, ...]:
    """Split a group over 128 members by the hex digits of the SHA-256 of each name."""
    below: list[GraphObject] = []
    edges = {role: target for role, target in members.values()}
    if len(members) > 128:
        pages: dict[str, dict[str, tuple[str, str]]] = {}
        for key, member in members.items():
            pages.setdefault(sha256(key.encode()).hexdigest()[depth], {})[key] = member
        edges = {}
        for digit, page in sorted(pages.items()):
            made = _paged(purpose, page, depth + 1)
            edges[f"page:{digit}"] = made[0].id
            below += made
    value = {"purpose": purpose, "count": len(members)}
    listed = [{"role": role, "target": edges[role]} for role in sorted(edges)]
    top = named(GraphNode.from_dict({"kind": "group", "value": value, "edges": listed}))
    return (top, *below)
