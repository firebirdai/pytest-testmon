"""Wire values shared by TestTorrent's collaborative v2 operations.

Node addresses use the API 1.2 canonical format. A page cursor and an event
cursor are opaque, independent service positions.
"""

import json
import math
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from json.encoder import encode_basestring
from typing import TypeVar


PREFIX = b"proof-graph-v1\0"


JSON_INTEGER_MAX = 2**53 - 1


KINDS = frozenset({"input", "group", "question", "answer", "observation"})


T = TypeVar("T")


class ProtocolError(ValueError):
    """The peer returned a response incompatible with the approved protocol."""


def is_address(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and not value.strip("0123456789abcdef")
    )


def _number(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError("canonical JSON requires a finite number")
    if value == 0:
        return "0"
    if value.is_integer() and abs(value) > JSON_INTEGER_MAX:
        raise ValueError("use a typed string for an exact quantity outside JSON range")
    decimal = Decimal(repr(value))
    if 1e-6 <= abs(value) < 1e21:
        result = format(decimal, "f")
        return result.rstrip("0").rstrip(".") if "." in result else result
    digits, exponent = format(decimal.normalize(), "e").split("e")
    return f"{digits}e{int(exponent):+d}"


def _canonical(value: object) -> str:
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if type(value) is int:
        if abs(value) > JSON_INTEGER_MAX:
            raise ValueError(
                "use a typed string for an exact quantity outside JSON range"
            )
        return str(value)
    if type(value) is float:
        return _number(value)
    if isinstance(value, str):
        value.encode("utf-8")
        return encode_basestring(value)
    if isinstance(value, (tuple, list)):
        return "[" + ",".join(map(_canonical, value)) + "]"
    if isinstance(value, dict) and all(isinstance(key, str) for key in value):
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return (
            "{"
            + ",".join(_canonical(key) + ":" + _canonical(value[key]) for key in keys)
            + "}"
        )
    raise ValueError("invalid value in canonical JSON")


def canonical_json(value: object) -> bytes:
    """Serialize canonical UTF-8 JSON suitable for use in a node identity."""
    return _canonical(value).encode("utf-8")


@dataclass(frozen=True, slots=True)
class Node:
    """An immutable graph object, addressed independently of revisions and attempts."""

    id: str
    canonical: bytes
    edges: tuple[tuple[str, str], ...]

    @property
    def object(self) -> dict:
        return json.loads(self.canonical)

    @classmethod
    def create(
        cls, kind: str, value: dict, edges: Iterable[tuple[str, str]] = ()
    ) -> "Node":
        edges = tuple(sorted(edges, key=lambda edge: edge[0].encode("utf-16-be")))
        if (
            kind not in KINDS
            or not isinstance(value, dict)
            or len({role for role, _ in edges}) != len(edges)
            or any(not role or not is_address(target) for role, target in edges)
        ):
            raise ProtocolError("invalid graph node kind, value, or named edges")
        document = {
            "kind": kind,
            "value": value,
            "edges": [{"role": role, "target": target} for role, target in edges],
        }
        canonical = canonical_json(document)
        return cls(sha256(PREFIX + canonical).hexdigest(), canonical, edges)

    @classmethod
    def verify(cls, address: str, raw: object) -> "Node":
        if not isinstance(raw, dict) or raw.keys() != {"kind", "value", "edges"}:
            raise ProtocolError("invalid node")
        edges = raw["edges"]
        if not isinstance(edges, list) or any(
            not isinstance(edge, dict)
            or edge.keys() != {"role", "target"}
            or not isinstance(edge["role"], str)
            or not is_address(edge["target"])
            for edge in edges
        ):
            raise ProtocolError("invalid node edges")
        try:
            node = cls.create(
                raw["kind"],
                raw["value"],
                [(edge["role"], edge["target"]) for edge in edges],
            )
        except (TypeError, ValueError, UnicodeError) as exc:
            raise ProtocolError("invalid node encoding") from exc
        if node.id != address or node.canonical != canonical_json(raw):
            raise ProtocolError("node does not match its content address or edge order")
        return node


def group(purpose: str, edges: Iterable[tuple[str, str]]) -> Node:
    """Group named children without tying their identity to a specific parent."""
    edges = tuple(edges)
    return Node.create("group", {"purpose": purpose, "count": len(edges)}, edges)


def paged_group(
    purpose: str, edges: Iterable[tuple[str, str]], width: int = 128
) -> tuple[Node, ...]:
    """Return bounded prefix pages whose other branches survive an insertion."""
    if width < 2:
        raise ValueError("graph page width must allow at least two children")
    members = [
        (sha256(role.encode("utf-8")).hexdigest(), (role, target))
        for role, target in edges
    ]
    if len({edge[0] for _, edge in members}) != len(members):
        raise ProtocolError("duplicate role in graph group")
    nodes: list[Node] = []

    def build(page, offset):
        if len(page) <= width:
            result = group(purpose, (edge for _, edge in page))
        else:
            partitions = {}
            for address, edge in page:
                if offset == len(address):
                    raise ProtocolError(
                        "multiple graph roles have the same page address"
                    )
                partitions.setdefault(address[offset], []).append((address, edge))
            children = [
                (f"page:{branch}", build(partitions[branch], offset + 1).id)
                for branch in sorted(partitions)
            ]
            result = group(purpose, children)
        nodes.append(result)
        return result

    build(members, 0)
    return tuple(nodes)
