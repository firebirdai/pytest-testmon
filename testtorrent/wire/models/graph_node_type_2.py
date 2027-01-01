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
    from ..models.question_node_value import QuestionNodeValue


T = TypeVar("T", bound="GraphNodeType2")


@_attrs_define
class GraphNodeType2:
    """
    Attributes:
        kind (Literal['question']):
        value (QuestionNodeValue): The server reads three rules. bind.process, phase setup, parameters {"slot": name},
            outputs {"value": "value-digest"}: what a run's process has for a name outside the root; its answer belongs to
            the run that made it. The answer's digest is HMAC-SHA-256 with digestKey of the byte 1 followed by the value, or
            of the byte 0 when the name has none; a file: value is the file's bytes; a listing: value is the canonical JSON
            (RFC 8785) of the sorted names of the directory's entries. split.python and split.config, phase intermediate,
            one edge content: the names inside a file's content.
        edges (list[GraphEdge]):
    """

    kind: Literal["question"]
    value: QuestionNodeValue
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
        from ..models.question_node_value import QuestionNodeValue

        d = dict(src_dict)
        kind = cast(Literal["question"], d.pop("kind"))
        if kind != "question":
            raise ValueError(f"kind must match const 'question', got '{kind}'")

        value = QuestionNodeValue.from_dict(d.pop("value"))

        edges = []
        _edges = d.pop("edges")
        for edges_item_data in _edges:
            edges_item = GraphEdge.from_dict(edges_item_data)

            edges.append(edges_item)

        graph_node_type_2 = cls(
            kind=kind,
            value=value,
            edges=edges,
        )

        return graph_node_type_2
