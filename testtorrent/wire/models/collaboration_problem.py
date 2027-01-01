from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.collaboration_problem_errors import CollaborationProblemErrors
    from ..models.collaboration_problem_missing import CollaborationProblemMissing
    from ..models.plan_summary import PlanSummary


T = TypeVar("T", bound="CollaborationProblem")


@_attrs_define
class CollaborationProblem:
    """RFC 9457 Problem. The stable type URI and HTTP status drive program behavior.

    Attributes:
        type_ (str):
        title (str):
        status (int):
        detail (str):
        errors (CollaborationProblemErrors | Unset):
        missing (CollaborationProblemMissing | Unset): Ordered page. nextCursor is null for an empty or final page. Page
            cursors are scoped to one snapshot and never serve as SSE event IDs.
        version (str | Unset):
        event_cursor (str | Unset):
        summary (PlanSummary | Unset):
    """

    type_: str
    title: str
    status: int
    detail: str
    errors: CollaborationProblemErrors | Unset = UNSET
    missing: CollaborationProblemMissing | Unset = UNSET
    version: str | Unset = UNSET
    event_cursor: str | Unset = UNSET
    summary: PlanSummary | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        type_ = self.type_

        title = self.title

        status = self.status

        detail = self.detail

        errors: dict[str, Any] | Unset = UNSET
        if not isinstance(self.errors, Unset):
            errors = self.errors.to_dict()

        missing: dict[str, Any] | Unset = UNSET
        if not isinstance(self.missing, Unset):
            missing = self.missing.to_dict()

        version = self.version

        event_cursor = self.event_cursor

        summary: dict[str, Any] | Unset = UNSET
        if not isinstance(self.summary, Unset):
            summary = self.summary.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "type": type_,
                "title": title,
                "status": status,
                "detail": detail,
            }
        )
        if errors is not UNSET:
            field_dict["errors"] = errors
        if missing is not UNSET:
            field_dict["missing"] = missing
        if version is not UNSET:
            field_dict["version"] = version
        if event_cursor is not UNSET:
            field_dict["eventCursor"] = event_cursor
        if summary is not UNSET:
            field_dict["summary"] = summary

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.collaboration_problem_errors import CollaborationProblemErrors
        from ..models.collaboration_problem_missing import CollaborationProblemMissing
        from ..models.plan_summary import PlanSummary

        d = dict(src_dict)
        type_ = d.pop("type")

        title = d.pop("title")

        status = d.pop("status")

        detail = d.pop("detail")

        _errors = d.pop("errors", UNSET)
        errors: CollaborationProblemErrors | Unset
        if isinstance(_errors, Unset):
            errors = UNSET
        else:
            errors = CollaborationProblemErrors.from_dict(_errors)

        _missing = d.pop("missing", UNSET)
        missing: CollaborationProblemMissing | Unset
        if isinstance(_missing, Unset):
            missing = UNSET
        else:
            missing = CollaborationProblemMissing.from_dict(_missing)

        version = d.pop("version", UNSET)

        event_cursor = d.pop("eventCursor", UNSET)

        _summary = d.pop("summary", UNSET)
        summary: PlanSummary | Unset
        if isinstance(_summary, Unset):
            summary = UNSET
        else:
            summary = PlanSummary.from_dict(_summary)

        collaboration_problem = cls(
            type_=type_,
            title=title,
            status=status,
            detail=detail,
            errors=errors,
            missing=missing,
            version=version,
            event_cursor=event_cursor,
            summary=summary,
        )

        return collaboration_problem
