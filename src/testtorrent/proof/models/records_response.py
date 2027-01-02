from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.records_response_shared import RecordsResponseShared


T = TypeVar("T", bound="RecordsResponse")


@_attrs_define
class RecordsResponse:
    """
    Attributes:
        records (list[list[str]]):
        shared (RecordsResponseShared): Shared part bodies by hash, for the hashes asked for.
    """

    records: list[list[str]]
    shared: RecordsResponseShared
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        records = []
        for records_item_data in self.records:
            records_item = records_item_data

            records.append(records_item)

        shared = self.shared.to_dict()

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "records": records,
                "shared": shared,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.records_response_shared import RecordsResponseShared

        d = dict(src_dict)
        records = []
        _records = d.pop("records")
        for records_item_data in _records:
            records_item = cast(list[str], records_item_data)

            records.append(records_item)

        shared = RecordsResponseShared.from_dict(d.pop("shared"))

        records_response = cls(
            records=records,
            shared=shared,
        )

        records_response.additional_properties = d
        return records_response

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
