from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

from ..models.attempt_receipt_type_1_disposition import AttemptReceiptType1Disposition

T = TypeVar("T", bound="AttemptReceiptType1")


@_attrs_define
class AttemptReceiptType1:
    """
    Attributes:
        attempt (UUID):
        disposition (AttemptReceiptType1Disposition):
        generation (int):
    """

    attempt: UUID
    disposition: AttemptReceiptType1Disposition
    generation: int

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        disposition = self.disposition.value

        generation = self.generation

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "attempt": attempt,
                "disposition": disposition,
                "generation": generation,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        attempt = UUID(d.pop("attempt"))

        disposition = AttemptReceiptType1Disposition(d.pop("disposition"))

        generation = d.pop("generation")

        attempt_receipt_type_1 = cls(
            attempt=attempt,
            disposition=disposition,
            generation=generation,
        )

        return attempt_receipt_type_1
