from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

from ..models.completion_receipt_outcome import CompletionReceiptOutcome

if TYPE_CHECKING:
    from ..models.plan_summary import PlanSummary


T = TypeVar("T", bound="CompletionReceipt")


@_attrs_define
class CompletionReceipt:
    """
    Attributes:
        run (UUID):
        outcome (CompletionReceiptOutcome):
        version (str):
        event_cursor (str):
        summary (PlanSummary):
    """

    run: UUID
    outcome: CompletionReceiptOutcome
    version: str
    event_cursor: str
    summary: PlanSummary

    def to_dict(self) -> dict[str, Any]:
        run = str(self.run)

        outcome = self.outcome.value

        version = self.version

        event_cursor = self.event_cursor

        summary = self.summary.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "run": run,
                "outcome": outcome,
                "version": version,
                "eventCursor": event_cursor,
                "summary": summary,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.plan_summary import PlanSummary

        d = dict(src_dict)
        run = UUID(d.pop("run"))

        outcome = CompletionReceiptOutcome(d.pop("outcome"))

        version = d.pop("version")

        event_cursor = d.pop("eventCursor")

        summary = PlanSummary.from_dict(d.pop("summary"))

        completion_receipt = cls(
            run=run,
            outcome=outcome,
            version=version,
            event_cursor=event_cursor,
            summary=summary,
        )

        return completion_receipt
