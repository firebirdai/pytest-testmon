from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.proof_manifest import ProofManifest


T = TypeVar("T", bound="PostV2ProofsCertifyBatchBodyCertificatesItem")


@_attrs_define
class PostV2ProofsCertifyBatchBodyCertificatesItem:
    """
    Attributes:
        manifest (ProofManifest):
        junit (str):
    """

    manifest: ProofManifest
    junit: str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        manifest = self.manifest.to_dict()

        junit = self.junit

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "manifest": manifest,
                "junit": junit,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.proof_manifest import ProofManifest

        d = dict(src_dict)
        manifest = ProofManifest.from_dict(d.pop("manifest"))

        junit = d.pop("junit")

        post_v2_proofs_certify_batch_body_certificates_item = cls(
            manifest=manifest,
            junit=junit,
        )

        post_v2_proofs_certify_batch_body_certificates_item.additional_properties = d
        return post_v2_proofs_certify_batch_body_certificates_item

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
