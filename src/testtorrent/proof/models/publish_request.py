from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.proof import Proof
    from ..models.publish_request_shared import PublishRequestShared


T = TypeVar("T", bound="PublishRequest")


@_attrs_define
class PublishRequest:
    """
    Example:
        {'job': 'job-1', 'proofs': [{'test': 'tests/test_cart.py::test_total', 'fingerprint': 'f1', 'verdict': 'passed',
            'record': 'r1'}], 'shared': {'h1': 'common'}}

    Attributes:
        job (str):
        proofs (list[Proof]):
        shared (PublishRequestShared | Unset): Shared part bodies by hash. Sent once.
    """

    job: str
    proofs: list[Proof]
    shared: PublishRequestShared | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        job = self.job

        proofs = []
        for proofs_item_data in self.proofs:
            proofs_item = proofs_item_data.to_dict()
            proofs.append(proofs_item)

        shared: dict[str, Any] | Unset = UNSET
        if not isinstance(self.shared, Unset):
            shared = self.shared.to_dict()

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "job": job,
                "proofs": proofs,
            }
        )
        if shared is not UNSET:
            field_dict["shared"] = shared

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.proof import Proof
        from ..models.publish_request_shared import PublishRequestShared

        d = dict(src_dict)
        job = d.pop("job")

        proofs = []
        _proofs = d.pop("proofs")
        for proofs_item_data in _proofs:
            proofs_item = Proof.from_dict(proofs_item_data)

            proofs.append(proofs_item)

        _shared = d.pop("shared", UNSET)
        shared: PublishRequestShared | Unset
        if isinstance(_shared, Unset):
            shared = UNSET
        else:
            shared = PublishRequestShared.from_dict(_shared)

        publish_request = cls(
            job=job,
            proofs=proofs,
            shared=shared,
        )

        publish_request.additional_properties = d
        return publish_request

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
