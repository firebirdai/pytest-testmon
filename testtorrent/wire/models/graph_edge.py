from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="GraphEdge")


@_attrs_define
class GraphEdge:
    """
    Attributes:
        role (str):
        target (str):
    """

    role: str
    target: str

    def to_dict(self) -> dict[str, Any]:
        role = self.role

        target = self.target

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "role": role,
                "target": target,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        role = d.pop("role")

        target = d.pop("target")

        graph_edge = cls(
            role=role,
            target=target,
        )

        return graph_edge
