from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.proof_outcome import ProofOutcome


T = TypeVar("T", bound="PostV2ProofsCertifyBatchResponse200Item")


@_attrs_define
class PostV2ProofsCertifyBatchResponse200Item:
    """
    Attributes:
        outcome (None | ProofOutcome):
        error (None | str):
    """

    outcome: None | ProofOutcome
    error: None | str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        from ..models.proof_outcome import ProofOutcome

        outcome: dict[str, Any] | None
        if isinstance(self.outcome, ProofOutcome):
            outcome = self.outcome.to_dict()
        else:
            outcome = self.outcome

        error: None | str
        error = self.error

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "outcome": outcome,
                "error": error,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.proof_outcome import ProofOutcome

        d = dict(src_dict)

        def _parse_outcome(data: object) -> None | ProofOutcome:
            if data is None:
                return data
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                outcome_type_0 = ProofOutcome.from_dict(data)

                return outcome_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            return cast(None | ProofOutcome, data)

        outcome = _parse_outcome(d.pop("outcome"))

        def _parse_error(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        error = _parse_error(d.pop("error"))

        post_v2_proofs_certify_batch_response_200_item = cls(
            outcome=outcome,
            error=error,
        )

        post_v2_proofs_certify_batch_response_200_item.additional_properties = d
        return post_v2_proofs_certify_batch_response_200_item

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
