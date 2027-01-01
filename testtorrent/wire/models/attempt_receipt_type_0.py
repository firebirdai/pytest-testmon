from __future__ import annotations

from collections.abc import Mapping
from typing import (
    Any,
    Literal,
    Self,
    TypeVar,
    cast,
)
from uuid import UUID

from attrs import define as _attrs_define

T = TypeVar("T", bound="AttemptReceiptType0")


@_attrs_define
class AttemptReceiptType0:
    """
    Attributes:
        attempt (UUID):
        disposition (Literal['start']):
        generation (int):
    """

    attempt: UUID
    disposition: Literal["start"]
    generation: int

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        disposition = self.disposition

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

        disposition = cast(Literal["start"], d.pop("disposition"))
        if disposition != "start":
            raise ValueError(
                f"disposition must match const 'start', got '{disposition}'"
            )

        generation = d.pop("generation")

        attempt_receipt_type_0 = cls(
            attempt=attempt,
            disposition=disposition,
            generation=generation,
        )

        return attempt_receipt_type_0
