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
    from ..models.answer_node_value import AnswerNodeValue
    from ..models.graph_edge import GraphEdge


T = TypeVar("T", bound="GraphNodeType3")


@_attrs_define
class GraphNodeType3:
    """
    Attributes:
        kind (Literal['answer']):
        value (AnswerNodeValue):
        edges (list[GraphEdge]):
    """

    kind: Literal["answer"]
    value: AnswerNodeValue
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
        from ..models.answer_node_value import AnswerNodeValue
        from ..models.graph_edge import GraphEdge

        d = dict(src_dict)
        kind = cast(Literal["answer"], d.pop("kind"))
        if kind != "answer":
            raise ValueError(f"kind must match const 'answer', got '{kind}'")

        value = AnswerNodeValue.from_dict(d.pop("value"))

        edges = []
        _edges = d.pop("edges")
        for edges_item_data in _edges:
            edges_item = GraphEdge.from_dict(edges_item_data)

            edges.append(edges_item)

        graph_node_type_3 = cls(
            kind=kind,
            value=value,
            edges=edges,
        )

        return graph_node_type_3
