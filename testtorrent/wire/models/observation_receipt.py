from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast
from uuid import UUID

from attrs import define as _attrs_define

from ..models.observation_receipt_disposition import ObservationReceiptDisposition

T = TypeVar("T", bound="ObservationReceipt")


@_attrs_define
class ObservationReceipt:
    """
    Attributes:
        attempt (UUID):
        decision (None | str):
        disposition (ObservationReceiptDisposition):
    """

    attempt: UUID
    decision: None | str
    disposition: ObservationReceiptDisposition

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        decision: None | str
        decision = self.decision

        disposition = self.disposition.value

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "attempt": attempt,
                "decision": decision,
                "disposition": disposition,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        attempt = UUID(d.pop("attempt"))

        def _parse_decision(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        decision = _parse_decision(d.pop("decision"))

        disposition = ObservationReceiptDisposition(d.pop("disposition"))

        observation_receipt = cls(
            attempt=attempt,
            decision=decision,
            disposition=disposition,
        )

        return observation_receipt
