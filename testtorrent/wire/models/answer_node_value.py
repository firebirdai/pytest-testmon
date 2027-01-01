from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="AnswerNodeValue")


@_attrs_define
class AnswerNodeValue:
    """
    Attributes:
        output (str):
        type_ (str):
        digest (str):
    """

    output: str
    type_: str
    digest: str

    def to_dict(self) -> dict[str, Any]:
        output = self.output

        type_ = self.type_

        digest = self.digest

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "output": output,
                "type": type_,
                "digest": digest,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        output = d.pop("output")

        type_ = d.pop("type")

        digest = d.pop("digest")

        answer_node_value = cls(
            output=output,
            type_=type_,
            digest=digest,
        )

        return answer_node_value
