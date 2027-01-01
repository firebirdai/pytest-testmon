from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

T = TypeVar("T", bound="ObservationBatchItemsItem")


@_attrs_define
class ObservationBatchItemsItem:
    """
    Attributes:
        attempt (UUID):
        generation (int):
        question (str):
        evidence (str):
    """

    attempt: UUID
    generation: int
    question: str
    evidence: str

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        generation = self.generation

        question = self.question

        evidence = self.evidence

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "attempt": attempt,
                "generation": generation,
                "question": question,
                "evidence": evidence,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        attempt = UUID(d.pop("attempt"))

        generation = d.pop("generation")

        question = d.pop("question")

        evidence = d.pop("evidence")

        observation_batch_items_item = cls(
            attempt=attempt,
            generation=generation,
            question=question,
            evidence=evidence,
        )

        return observation_batch_items_item
