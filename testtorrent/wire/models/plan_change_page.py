from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.plan_change_page_meta import PlanChangePageMeta
    from ..models.plan_change_type_0 import PlanChangeType0
    from ..models.plan_change_type_1 import PlanChangeType1


T = TypeVar("T", bound="PlanChangePage")


@_attrs_define
class PlanChangePage:
    """Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped to one snapshot and never serve
    as SSE event IDs.

        Attributes:
            data (list[PlanChangeType0 | PlanChangeType1]):
            meta (PlanChangePageMeta):
    """

    data: list[PlanChangeType0 | PlanChangeType1]
    meta: PlanChangePageMeta

    def to_dict(self) -> dict[str, Any]:
        from ..models.plan_change_type_0 import PlanChangeType0

        data = []
        for data_item_data in self.data:
            data_item: dict[str, Any]
            if isinstance(data_item_data, PlanChangeType0):
                data_item = data_item_data.to_dict()
            else:
                data_item = data_item_data.to_dict()

            data.append(data_item)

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
        from ..models.plan_change_page_meta import PlanChangePageMeta
        from ..models.plan_change_type_0 import PlanChangeType0
        from ..models.plan_change_type_1 import PlanChangeType1

        d = dict(src_dict)
        data = []
        _data = d.pop("data")
        for data_item_data in _data:

            def _parse_data_item(data: object) -> PlanChangeType0 | PlanChangeType1:
                try:
                    if not isinstance(data, dict):
                        raise TypeError()
                    componentsschemas_plan_change_type_0 = PlanChangeType0.from_dict(
                        data
                    )

                    return componentsschemas_plan_change_type_0
                except (TypeError, ValueError, AttributeError, KeyError):
                    pass
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_plan_change_type_1 = PlanChangeType1.from_dict(data)

                return componentsschemas_plan_change_type_1

            data_item = _parse_data_item(data_item_data)

            data.append(data_item)

        meta = PlanChangePageMeta.from_dict(d.pop("meta"))

        plan_change_page = cls(
            data=data,
            meta=meta,
        )

        return plan_change_page
