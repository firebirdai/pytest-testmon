from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.graph_node_type_0 import GraphNodeType0
    from ..models.graph_node_type_1 import GraphNodeType1
    from ..models.graph_node_type_2 import GraphNodeType2
    from ..models.graph_node_type_3 import GraphNodeType3
    from ..models.graph_node_type_4 import GraphNodeType4
    from ..models.graph_node_type_5 import GraphNodeType5


T = TypeVar("T", bound="ExchangeReceiptObjectItem")


@_attrs_define
class ExchangeReceiptObjectItem:
    """
    Attributes:
        id (str):
        node (GraphNodeType0 | GraphNodeType1 | GraphNodeType2 | GraphNodeType3 | GraphNodeType4 | GraphNodeType5):
            Address this node with SHA-256 of UTF-8 proof-graph-v1, a zero byte, then RFC 8785 canonical JSON. Edge roles
            are unique and sorted. requires:<name> names an outstanding prerequisite question. A discovery observation may
            attach output:goals to a question-group answer with a value edge to the closed group. An observation includes
            question and dependencies edges; question is the started question and what the run read is in dependencies. An
            observation of a cleanup-phase question carries a covers edge to a group whose roles are the body-phase
            questions it ran after, each leading to the observation of that question it judged. A result stands for a body
            question only while that target is the body question's standing observation; a body question that ran again has
            no cleanup result until a cleanup covers the new observation. It satisfies or fails a test only if the group
            holds that test's body question. A failure stands for its observation and no later cleanup result replaces it.
            The server trusts the group. A setup or cleanup answer is found for other runs only when the question has
            parameter fixturePolicy "pure" and no output of type live-resource. A body observation that requested a fixture
            carries requires:setup:<fixture>@<site> and requires:cleanup:<fixture>@<site> edges to those questions; they
            count as requirements of every aggregate that requires the body question, in every run that reuses the answer,
            while that answer stands. A withdrawal includes withdraws. An answer may carry one edge report to a text node,
            which a person reads and the server does not: send it by exchange with the answer, and name it in want to read
            it.
    """

    id: str
    node: (
        GraphNodeType0
        | GraphNodeType1
        | GraphNodeType2
        | GraphNodeType3
        | GraphNodeType4
        | GraphNodeType5
    )

    def to_dict(self) -> dict[str, Any]:
        from ..models.graph_node_type_0 import GraphNodeType0
        from ..models.graph_node_type_1 import GraphNodeType1
        from ..models.graph_node_type_2 import GraphNodeType2
        from ..models.graph_node_type_3 import GraphNodeType3
        from ..models.graph_node_type_4 import GraphNodeType4

        id = self.id

        node: dict[str, Any]
        if (
            isinstance(self.node, GraphNodeType0)
            or isinstance(self.node, GraphNodeType1)
            or isinstance(self.node, GraphNodeType2)
            or isinstance(self.node, GraphNodeType3)
            or isinstance(self.node, GraphNodeType4)
        ):
            node = self.node.to_dict()
        else:
            node = self.node.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "id": id,
                "node": node,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.graph_node_type_0 import GraphNodeType0
        from ..models.graph_node_type_1 import GraphNodeType1
        from ..models.graph_node_type_2 import GraphNodeType2
        from ..models.graph_node_type_3 import GraphNodeType3
        from ..models.graph_node_type_4 import GraphNodeType4
        from ..models.graph_node_type_5 import GraphNodeType5

        d = dict(src_dict)
        id = d.pop("id")

        def _parse_node(
            data: object,
        ) -> (
            GraphNodeType0
            | GraphNodeType1
            | GraphNodeType2
            | GraphNodeType3
            | GraphNodeType4
            | GraphNodeType5
        ):
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_graph_node_type_0 = GraphNodeType0.from_dict(data)

                return componentsschemas_graph_node_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_graph_node_type_1 = GraphNodeType1.from_dict(data)

                return componentsschemas_graph_node_type_1
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_graph_node_type_2 = GraphNodeType2.from_dict(data)

                return componentsschemas_graph_node_type_2
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_graph_node_type_3 = GraphNodeType3.from_dict(data)

                return componentsschemas_graph_node_type_3
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_graph_node_type_4 = GraphNodeType4.from_dict(data)

                return componentsschemas_graph_node_type_4
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            if not isinstance(data, dict):
                raise TypeError()
            componentsschemas_graph_node_type_5 = GraphNodeType5.from_dict(data)

            return componentsschemas_graph_node_type_5

        node = _parse_node(d.pop("node"))

        exchange_receipt_object_item = cls(
            id=id,
            node=node,
        )

        return exchange_receipt_object_item
