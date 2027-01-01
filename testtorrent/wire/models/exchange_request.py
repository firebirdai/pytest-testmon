from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.graph_object import GraphObject


T = TypeVar("T", bound="ExchangeRequest")


@_attrs_define
class ExchangeRequest:
    """
    Attributes:
        ids (list[str] | Unset):
        objects (list[GraphObject] | Unset):
        want (list[str] | Unset):
    """

    ids: list[str] | Unset = UNSET
    objects: list[GraphObject] | Unset = UNSET
    want: list[str] | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        ids: list[str] | Unset = UNSET
        if not isinstance(self.ids, Unset):
            ids = self.ids

        objects: list[dict[str, Any]] | Unset = UNSET
        if not isinstance(self.objects, Unset):
            objects = []
            for objects_item_data in self.objects:
                objects_item = objects_item_data.to_dict()
                objects.append(objects_item)

        want: list[str] | Unset = UNSET
        if not isinstance(self.want, Unset):
            want = self.want

        field_dict: dict[str, Any] = {}

        field_dict.update({})
        if ids is not UNSET:
            field_dict["ids"] = ids
        if objects is not UNSET:
            field_dict["objects"] = objects
        if want is not UNSET:
            field_dict["want"] = want

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.graph_object import GraphObject

        d = dict(src_dict)
        ids = cast(list[str], d.pop("ids", UNSET))

        _objects = d.pop("objects", UNSET)
        objects: list[GraphObject] | Unset = UNSET
        if _objects is not UNSET:
            objects = []
            for objects_item_data in _objects:
                objects_item = GraphObject.from_dict(objects_item_data)

                objects.append(objects_item)

        want = cast(list[str], d.pop("want", UNSET))

        exchange_request = cls(
            ids=ids,
            objects=objects,
            want=want,
        )

        return exchange_request
