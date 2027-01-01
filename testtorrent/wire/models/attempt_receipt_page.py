from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.attempt_receipt_page_meta import AttemptReceiptPageMeta
    from ..models.attempt_receipt_type_0 import AttemptReceiptType0
    from ..models.attempt_receipt_type_1 import AttemptReceiptType1


T = TypeVar("T", bound="AttemptReceiptPage")


@_attrs_define
class AttemptReceiptPage:
    """Ordered page. nextCursor is null for an empty or final page. Page cursors are scoped to one snapshot and never serve
    as SSE event IDs.

        Attributes:
            data (list[AttemptReceiptType0 | AttemptReceiptType1]):
            meta (AttemptReceiptPageMeta):
    """

    data: list[AttemptReceiptType0 | AttemptReceiptType1]
    meta: AttemptReceiptPageMeta

    def to_dict(self) -> dict[str, Any]:
        from ..models.attempt_receipt_type_0 import AttemptReceiptType0

        data = []
        for data_item_data in self.data:
            data_item: dict[str, Any]
            if isinstance(data_item_data, AttemptReceiptType0):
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
        from ..models.attempt_receipt_page_meta import AttemptReceiptPageMeta
        from ..models.attempt_receipt_type_0 import AttemptReceiptType0
        from ..models.attempt_receipt_type_1 import AttemptReceiptType1

        d = dict(src_dict)
        data = []
        _data = d.pop("data")
        for data_item_data in _data:

            def _parse_data_item(
                data: object,
            ) -> AttemptReceiptType0 | AttemptReceiptType1:
                try:
                    if not isinstance(data, dict):
                        raise TypeError()
                    componentsschemas_attempt_receipt_type_0 = (
                        AttemptReceiptType0.from_dict(data)
                    )

                    return componentsschemas_attempt_receipt_type_0
                except (TypeError, ValueError, AttributeError, KeyError):
                    pass
                if not isinstance(data, dict):
                    raise TypeError()
                componentsschemas_attempt_receipt_type_1 = (
                    AttemptReceiptType1.from_dict(data)
                )

                return componentsschemas_attempt_receipt_type_1

            data_item = _parse_data_item(data_item_data)

            data.append(data_item)

        meta = AttemptReceiptPageMeta.from_dict(d.pop("meta"))

        attempt_receipt_page = cls(
            data=data,
            meta=meta,
        )

        return attempt_receipt_page
