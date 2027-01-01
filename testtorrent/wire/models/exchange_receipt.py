from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

if TYPE_CHECKING:
    from ..models.exchange_receipt_object_item import ExchangeReceiptObjectItem


T = TypeVar("T", bound="ExchangeReceipt")


@_attrs_define
class ExchangeReceipt:
    """
    Attributes:
        need (list[str]):
        accepted (list[str]):
        object_ (list[ExchangeReceiptObjectItem]):
    """

    need: list[str]
    accepted: list[str]
    object_: list[ExchangeReceiptObjectItem]

    def to_dict(self) -> dict[str, Any]:
        need = self.need

        accepted = self.accepted

        object_ = []
        for object_item_data in self.object_:
            object_item = object_item_data.to_dict()
            object_.append(object_item)

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "need": need,
                "accepted": accepted,
                "object": object_,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.exchange_receipt_object_item import ExchangeReceiptObjectItem

        d = dict(src_dict)
        need = cast(list[str], d.pop("need"))

        accepted = cast(list[str], d.pop("accepted"))

        object_ = []
        _object_ = d.pop("object")
        for object_item_data in _object_:
            object_item = ExchangeReceiptObjectItem.from_dict(object_item_data)

            object_.append(object_item)

        exchange_receipt = cls(
            need=need,
            accepted=accepted,
            object_=object_,
        )

        return exchange_receipt
