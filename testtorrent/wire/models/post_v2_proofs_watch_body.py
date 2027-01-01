from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

T = TypeVar("T", bound="PostV2ProofsWatchBody")


@_attrs_define
class PostV2ProofsWatchBody:
    """
    Attributes:
        fingerprints (list[str]):
        published (bool | Unset):  Default: False.
    """

    fingerprints: list[str]
    published: bool | Unset = False
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        fingerprints = self.fingerprints

        published = self.published

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "fingerprints": fingerprints,
            }
        )
        if published is not UNSET:
            field_dict["published"] = published

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        fingerprints = cast(list[str], d.pop("fingerprints"))

        published = d.pop("published", UNSET)

        post_v2_proofs_watch_body = cls(
            fingerprints=fingerprints,
            published=published,
        )

        post_v2_proofs_watch_body.additional_properties = d
        return post_v2_proofs_watch_body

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
