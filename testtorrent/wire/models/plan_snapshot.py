from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.plan_change_page import PlanChangePage
    from ..models.plan_summary import PlanSummary


T = TypeVar("T", bound="PlanSnapshot")


@_attrs_define
class PlanSnapshot:
    """
    Attributes:
        input_ (str):
        version (str):
        event_cursor (str):
        changes (PlanChangePage): Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped
            to one snapshot and never serve as SSE event IDs.
        summary (PlanSummary):
    """

    input_: str
    version: str
    event_cursor: str
    changes: PlanChangePage
    summary: PlanSummary

    def to_dict(self) -> dict[str, Any]:
        input_ = self.input_

        version = self.version

        event_cursor = self.event_cursor

        changes = self.changes.to_dict()

        summary = self.summary.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "input": input_,
                "version": version,
                "eventCursor": event_cursor,
                "changes": changes,
                "summary": summary,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.plan_change_page import PlanChangePage
        from ..models.plan_summary import PlanSummary

        d = dict(src_dict)
        input_ = d.pop("input")

        version = d.pop("version")

        event_cursor = d.pop("eventCursor")

        changes = PlanChangePage.from_dict(d.pop("changes"))

        summary = PlanSummary.from_dict(d.pop("summary"))

        plan_snapshot = cls(
            input_=input_,
            version=version,
            event_cursor=event_cursor,
            changes=changes,
            summary=summary,
        )

        return plan_snapshot
