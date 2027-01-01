from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

T = TypeVar("T", bound="AttemptBatchItemsItem")


@_attrs_define
class AttemptBatchItemsItem:
    """
    Attributes:
        attempt (UUID):
        question (str):
    """

    attempt: UUID
    question: str

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        question = self.question

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "attempt": attempt,
                "question": question,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        attempt = UUID(d.pop("attempt"))

        question = d.pop("question")

        attempt_batch_items_item = cls(
            attempt=attempt,
            question=question,
        )

        return attempt_batch_items_item
