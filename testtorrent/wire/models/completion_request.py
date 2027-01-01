from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.completion_request_outcome import CompletionRequestOutcome

T = TypeVar("T", bound="CompletionRequest")


@_attrs_define
class CompletionRequest:
    """
    Attributes:
        event_cursor (str):
        final_batch (int):
        outcome (CompletionRequestOutcome):
    """

    event_cursor: str
    final_batch: int
    outcome: CompletionRequestOutcome

    def to_dict(self) -> dict[str, Any]:
        event_cursor = self.event_cursor

        final_batch = self.final_batch

        outcome = self.outcome.value

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "eventCursor": event_cursor,
                "finalBatch": final_batch,
                "outcome": outcome,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        event_cursor = d.pop("eventCursor")

        final_batch = d.pop("finalBatch")

        outcome = CompletionRequestOutcome(d.pop("outcome"))

        completion_request = cls(
            event_cursor=event_cursor,
            final_batch=final_batch,
            outcome=outcome,
        )

        return completion_request
