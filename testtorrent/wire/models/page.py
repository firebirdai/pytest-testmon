from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.page_meta import PageMeta


T = TypeVar("T", bound="Page")


@_attrs_define
class Page:
    """Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped to one snapshot and never serve
    as SSE event IDs.

        Attributes:
            data (list[Any]):
            meta (PageMeta):
    """

    data: list[Any]
    meta: PageMeta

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
        from ..models.page_meta import PageMeta

        d = dict(src_dict)
        data = cast(list[Any], d.pop("data"))

        meta = PageMeta.from_dict(d.pop("meta"))

        page = cls(
            data=data,
            meta=meta,
        )

        return page
