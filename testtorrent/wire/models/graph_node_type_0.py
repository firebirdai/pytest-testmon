from __future__ import annotations

from collections.abc import Mapping
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    Self,
    TypeVar,
    cast,
)

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.graph_edge import GraphEdge
    from ..models.input_node_value import InputNodeValue


T = TypeVar("T", bound="GraphNodeType0")


@_attrs_define
class GraphNodeType0:
    """
    Attributes:
        kind (Literal['input']):
        value (InputNodeValue): A present input supplies digest. A file input's digest is the SHA-256 of its bytes. A
            directory in the root is an input of type directory, slot listing:<directory>, whose digest is the SHA-256 of
            the canonical JSON (RFC 8785) of the sorted names of all its entries, a subdirectory's name ending in /. Absence
            has no digest. An unresolved input is not observed absence. A name the client leaves out of the root is an input
            with presence withheld and no digest. A file: or listing: name with no input is absent when the root holds its
            parent directory's listing (the top directory is listing:.); with neither, the parent's own name is looked at
            the same way. A withheld name and a path under a withheld directory, an env: name and a package: name match
            nothing until the run binds them. The slot answer:<question id>, whose digest is the one output's digest, or
            with several the SHA-256 of the canonical JSON of the outputs' digests keyed by output name, or with none the
            SHA-256 of the canonical JSON of {"dependencies": <id of the observation's dependencies group>, "outcome": <its
            outcome>} taken from the standing observation, names another question's answer as a dependency: a changed answer
            changes it, and a question the run has no answer for matches nothing. Dependencies are inputs and groups of
            them; any other node there is refused. A listing:<directory> name is read from the root when the root holds the
            directory. The server takes the client's listing digest as it takes covers. A dependency on an env: or package:
            name is the answer slot of its bind.process question; a file: or listing: dependency keeps its own name.
        edges (list[GraphEdge]):
    """

    kind: Literal["input"]
    value: InputNodeValue
    edges: list[GraphEdge]

    def to_dict(self) -> dict[str, Any]:
        kind = self.kind

        value = self.value.to_dict()

        edges = []
        for edges_item_data in self.edges:
            edges_item = edges_item_data.to_dict()
            edges.append(edges_item)

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "kind": kind,
                "value": value,
                "edges": edges,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.graph_edge import GraphEdge
        from ..models.input_node_value import InputNodeValue

        d = dict(src_dict)
        kind = cast(Literal["input"], d.pop("kind"))
        if kind != "input":
            raise ValueError(f"kind must match const 'input', got '{kind}'")

        value = InputNodeValue.from_dict(d.pop("value"))

        edges = []
        _edges = d.pop("edges")
        for edges_item_data in _edges:
            edges_item = GraphEdge.from_dict(edges_item_data)

            edges.append(edges_item)

        graph_node_type_0 = cls(
            kind=kind,
            value=value,
            edges=edges,
        )

        return graph_node_type_0
