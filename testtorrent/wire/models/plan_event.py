from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.plan_change_page import PlanChangePage


T = TypeVar("T", bound="PlanEvent")


@_attrs_define
class PlanEvent:
    """
    Attributes:
        from_ (str):
        version (str):
        changes (PlanChangePage): Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped
            to one snapshot and never serve as SSE event IDs.
    """

    from_: str
    version: str
    changes: PlanChangePage

    def to_dict(self) -> dict[str, Any]:
        from_ = self.from_

        version = self.version

        changes = self.changes.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "from": from_,
                "version": version,
                "changes": changes,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.plan_change_page import PlanChangePage

        d = dict(src_dict)
        from_ = d.pop("from")

        version = d.pop("version")

        changes = PlanChangePage.from_dict(d.pop("changes"))

        plan_event = cls(
            from_=from_,
            version=version,
            changes=changes,
        )

        return plan_event
