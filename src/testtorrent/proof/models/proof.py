from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..models.proof_verdict import ProofVerdict
from ..types import UNSET, Unset

T = TypeVar("T", bound="Proof")


@_attrs_define
class Proof:
    """
    Attributes:
        test (str):
        fingerprint (str):
        verdict (ProofVerdict):
        record (str | Unset): Opaque. Stored once per distinct body per test. Absent when unchanged since the caller
            fetched it.
    """

    test: str
    fingerprint: str
    verdict: ProofVerdict
    record: str | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        test = self.test

        fingerprint = self.fingerprint

        verdict = self.verdict.value

        record = self.record

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "test": test,
                "fingerprint": fingerprint,
                "verdict": verdict,
            }
        )
        if record is not UNSET:
            field_dict["record"] = record

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        test = d.pop("test")

        fingerprint = d.pop("fingerprint")

        verdict = ProofVerdict(d.pop("verdict"))

        record = d.pop("record", UNSET)

        proof = cls(
            test=test,
            fingerprint=fingerprint,
            verdict=verdict,
            record=record,
        )

        proof.additional_properties = d
        return proof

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
