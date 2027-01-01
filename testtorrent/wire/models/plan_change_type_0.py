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
    from ..models.plan_fragment import PlanFragment


T = TypeVar("T", bound="PlanChangeType0")


@_attrs_define
class PlanChangeType0:
    """
    Attributes:
        type_ (Literal['upsert']):
        question (str):
        fragment (PlanFragment):
    """

    type_: Literal["upsert"]
    question: str
    fragment: PlanFragment

    def to_dict(self) -> dict[str, Any]:
        type_ = self.type_

        question = self.question

        fragment = self.fragment.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "type": type_,
                "question": question,
                "fragment": fragment,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.plan_fragment import PlanFragment

        d = dict(src_dict)
        type_ = cast(Literal["upsert"], d.pop("type"))
        if type_ != "upsert":
            raise ValueError(f"type must match const 'upsert', got '{type_}'")

        question = d.pop("question")

        fragment = PlanFragment.from_dict(d.pop("fragment"))

        plan_change_type_0 = cls(
            type_=type_,
            question=question,
            fragment=fragment,
        )

        return plan_change_type_0
