from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.post_v2_proofs_certify_batch_body_certificates_item import (
        PostV2ProofsCertifyBatchBodyCertificatesItem,
    )


T = TypeVar("T", bound="PostV2ProofsCertifyBatchBody")


@_attrs_define
class PostV2ProofsCertifyBatchBody:
    """
    Attributes:
        owner (str):
        certificates (list[PostV2ProofsCertifyBatchBodyCertificatesItem]):
    """

    owner: str
    certificates: list[PostV2ProofsCertifyBatchBodyCertificatesItem]
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        owner = self.owner

        certificates = []
        for certificates_item_data in self.certificates:
            certificates_item = certificates_item_data.to_dict()
            certificates.append(certificates_item)

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "owner": owner,
                "certificates": certificates,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.post_v2_proofs_certify_batch_body_certificates_item import (
            PostV2ProofsCertifyBatchBodyCertificatesItem,
        )

        d = dict(src_dict)
        owner = d.pop("owner")

        certificates = []
        _certificates = d.pop("certificates")
        for certificates_item_data in _certificates:
            certificates_item = PostV2ProofsCertifyBatchBodyCertificatesItem.from_dict(
                certificates_item_data
            )

            certificates.append(certificates_item)

        post_v2_proofs_certify_batch_body = cls(
            owner=owner,
            certificates=certificates,
        )

        post_v2_proofs_certify_batch_body.additional_properties = d
        return post_v2_proofs_certify_batch_body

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
