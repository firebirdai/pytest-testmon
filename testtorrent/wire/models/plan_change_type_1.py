from __future__ import annotations

from collections.abc import Mapping
from typing import (
    Any,
    Literal,
    Self,
    TypeVar,
    cast,
)

from attrs import define as _attrs_define

T = TypeVar("T", bound="PlanChangeType1")


@_attrs_define
class PlanChangeType1:
    """
    Attributes:
        type_ (Literal['remove']):
        question (str):
    """

    type_: Literal["remove"]
    question: str

    def to_dict(self) -> dict[str, Any]:
        type_ = self.type_

        question = self.question

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "type": type_,
                "question": question,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        type_ = cast(Literal["remove"], d.pop("type"))
        if type_ != "remove":
            raise ValueError(f"type must match const 'remove', got '{type_}'")

        question = d.pop("question")

        plan_change_type_1 = cls(
            type_=type_,
            question=question,
        )

        return plan_change_type_1
