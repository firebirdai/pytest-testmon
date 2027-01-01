from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.observation_receipt import ObservationReceipt
    from ..models.observation_receipt_page_meta import ObservationReceiptPageMeta


T = TypeVar("T", bound="ObservationReceiptPage")


@_attrs_define
class ObservationReceiptPage:
    """Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped to one snapshot and never serve
    as SSE event IDs.

        Attributes:
            data (list[ObservationReceipt]):
            meta (ObservationReceiptPageMeta):
    """

    data: list[ObservationReceipt]
    meta: ObservationReceiptPageMeta

    def to_dict(self) -> dict[str, Any]:
        data = []
        for data_item_data in self.data:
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
        from ..models.observation_receipt import ObservationReceipt
        from ..models.observation_receipt_page_meta import ObservationReceiptPageMeta

        d = dict(src_dict)
        data = []
        _data = d.pop("data")
        for data_item_data in _data:
            data_item = ObservationReceipt.from_dict(data_item_data)

            data.append(data_item)

        meta = ObservationReceiptPageMeta.from_dict(d.pop("meta"))

        observation_receipt_page = cls(
            data=data,
            meta=meta,
        )

        return observation_receipt_page
