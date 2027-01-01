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
    from ..models.observation_node_value import ObservationNodeValue


T = TypeVar("T", bound="GraphNodeType4")


@_attrs_define
class GraphNodeType4:
    """
    Attributes:
        kind (Literal['observation']):
        value (ObservationNodeValue):
        edges (list[GraphEdge]):
    """

    kind: Literal["observation"]
    value: ObservationNodeValue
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
        from ..models.observation_node_value import ObservationNodeValue

        d = dict(src_dict)
        kind = cast(Literal["observation"], d.pop("kind"))
        if kind != "observation":
            raise ValueError(f"kind must match const 'observation', got '{kind}'")

        value = ObservationNodeValue.from_dict(d.pop("value"))

        edges = []
        _edges = d.pop("edges")
        for edges_item_data in _edges:
            edges_item = GraphEdge.from_dict(edges_item_data)

            edges.append(edges_item)

        graph_node_type_4 = cls(
            kind=kind,
            value=value,
            edges=edges,
        )

        return graph_node_type_4
