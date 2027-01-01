from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..models.proof_outcome_state import ProofOutcomeState

T = TypeVar("T", bound="ProofOutcome")


@_attrs_define
class ProofOutcome:
    """
    Attributes:
        state (ProofOutcomeState):
        fingerprint (str):
        owner (str):
        evidence (None | str):
    """

    state: ProofOutcomeState
    fingerprint: str
    owner: str
    evidence: None | str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        state = self.state.value

        fingerprint = self.fingerprint

        owner = self.owner

        evidence: None | str
        evidence = self.evidence

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "state": state,
                "fingerprint": fingerprint,
                "owner": owner,
                "evidence": evidence,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        state = ProofOutcomeState(d.pop("state"))

        fingerprint = d.pop("fingerprint")

        owner = d.pop("owner")

        def _parse_evidence(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        evidence = _parse_evidence(d.pop("evidence"))

        proof_outcome = cls(
            state=state,
            fingerprint=fingerprint,
            owner=owner,
            evidence=evidence,
        )

        proof_outcome.additional_properties = d
        return proof_outcome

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
