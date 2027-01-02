from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..models.proof_always_run_reason import ProofAlwaysRunReason
from ..models.proof_verdict import ProofVerdict
from ..types import UNSET, Unset

T = TypeVar("T", bound="Proof")


@_attrs_define
class Proof:
    """
    Attributes:
        test (str):
        verdict (ProofVerdict):
        fingerprint (str | Unset): Absent when the inputs cannot be hashed.
        record (str | Unset): Opaque. Stored once per distinct body per test. Absent when unchanged since the caller
            fetched it.
        always_run_reason (ProofAlwaysRunReason | Unset): Present only when fingerprint is absent.
    """

    test: str
    verdict: ProofVerdict
    fingerprint: str | Unset = UNSET
    record: str | Unset = UNSET
    always_run_reason: ProofAlwaysRunReason | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        test = self.test

        verdict = self.verdict.value

        fingerprint = self.fingerprint

        record = self.record

        always_run_reason: str | Unset = UNSET
        if not isinstance(self.always_run_reason, Unset):
            always_run_reason = self.always_run_reason.value

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "test": test,
                "verdict": verdict,
            }
        )
        if fingerprint is not UNSET:
            field_dict["fingerprint"] = fingerprint
        if record is not UNSET:
            field_dict["record"] = record
        if always_run_reason is not UNSET:
            field_dict["always_run_reason"] = always_run_reason

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        test = d.pop("test")

        verdict = ProofVerdict(d.pop("verdict"))

        fingerprint = d.pop("fingerprint", UNSET)

        record = d.pop("record", UNSET)

        _always_run_reason = d.pop("always_run_reason", UNSET)
        always_run_reason: ProofAlwaysRunReason | Unset
        if isinstance(_always_run_reason, Unset):
            always_run_reason = UNSET
        else:
            always_run_reason = ProofAlwaysRunReason(_always_run_reason)

        proof = cls(
            test=test,
            verdict=verdict,
            fingerprint=fingerprint,
            record=record,
            always_run_reason=always_run_reason,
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
