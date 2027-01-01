"""The server's node naming: SHA-256 of ``proof-graph-v1``, a zero byte, RFC 8785 JSON."""

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from hashlib import sha256

PAGE = 128


def canonical(value: object) -> bytes:
    """RFC 8785 for what nodes hold: objects, arrays, strings, integers, booleans."""
    if isinstance(value, dict):
        members = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return (
            b"{"
            + b",".join(canonical(k) + b":" + canonical(value[k]) for k in members)
            + b"}"
        )
    if isinstance(value, (list, tuple)):
        return b"[" + b",".join(map(canonical, value)) + b"]"
    if isinstance(value, float):
        raise TypeError("graph nodes hold no floating point numbers")
    return json.dumps(value, ensure_ascii=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class Node:
    id: str
    kind: str
    value: dict
    edges: tuple[tuple[str, str], ...]

    @classmethod
    def of(cls, kind: str, value: dict, edges: Iterable[tuple[str, str]] = ()):
        edges = tuple(sorted(edges, key=lambda edge: edge[0].encode("utf-16-be")))
        body = {
            "kind": kind,
            "value": value,
            "edges": [{"role": role, "target": target} for role, target in edges],
        }
        name = sha256(b"proof-graph-v1\0" + canonical(body)).hexdigest()
        return cls(name, kind, value, edges)

    def wire(self) -> dict:
        edges = [{"role": role, "target": target} for role, target in self.edges]
        node = {"kind": self.kind, "value": self.value, "edges": edges}
        return {"id": self.id, "node": node}


def group(purpose: str, members: Mapping[str, str], into: dict, depth: int = 0) -> Node:
    """A named set of children. Over 128 members it splits into ``page:`` children."""
    if len(members) > PAGE:
        pages: dict[str, dict] = {}
        for role, target in members.items():
            digit = sha256(role.encode("utf-8")).hexdigest()[depth]
            pages.setdefault(digit, {})[role] = target
        members = {
            f"page:{digit}": group(purpose, page, into, depth + 1).id
            for digit, page in pages.items()
        }
    node = Node.of(
        "group", {"purpose": purpose, "count": len(members)}, members.items()
    )
    into[node.id] = node
    return node


def leaves(root: str, nodes: Mapping[str, Node]):
    """The members of a group, through its pages."""
    for role, target in nodes[root].edges:
        if role.startswith("page:"):
            yield from leaves(target, nodes)
        else:
            yield role, target
