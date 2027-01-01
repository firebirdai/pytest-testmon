from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.collaboration_problem_missing_meta import (
        CollaborationProblemMissingMeta,
    )


T = TypeVar("T", bound="CollaborationProblemMissing")


@_attrs_define
class CollaborationProblemMissing:
    """Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped to one snapshot and never serve
    as SSE event IDs.

        Attributes:
            data (list[str]):
            meta (CollaborationProblemMissingMeta):
    """

    data: list[str]
    meta: CollaborationProblemMissingMeta

    def to_dict(self) -> dict[str, Any]:
        data = self.data

        meta = self.meta.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "data": data,
                "meta": meta,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.collaboration_problem_missing_meta import (
            CollaborationProblemMissingMeta,
        )

        d = dict(src_dict)
        data = cast(list[str], d.pop("data"))

        meta = CollaborationProblemMissingMeta.from_dict(d.pop("meta"))

        collaboration_problem_missing = cls(
            data=data,
            meta=meta,
        )

        return collaboration_problem_missing
