from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="GroupNodeValue")


@_attrs_define
class GroupNodeValue:
    """
    Attributes:
        purpose (str):
        count (int):
    """

    purpose: str
    count: int

    def to_dict(self) -> dict[str, Any]:
        purpose = self.purpose

        count = self.count

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "purpose": purpose,
                "count": count,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        purpose = d.pop("purpose")

        count = d.pop("count")

        group_node_value = cls(
            purpose=purpose,
            count=count,
        )

        return group_node_value
