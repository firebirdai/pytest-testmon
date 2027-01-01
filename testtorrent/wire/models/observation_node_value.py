from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

from ..models.observation_node_value_outcome import ObservationNodeValueOutcome

T = TypeVar("T", bound="ObservationNodeValue")


@_attrs_define
class ObservationNodeValue:
    """
    Attributes:
        attempt (UUID):
        generation (int):
        outcome (ObservationNodeValueOutcome):
    """

    attempt: UUID
    generation: int
    outcome: ObservationNodeValueOutcome

    def to_dict(self) -> dict[str, Any]:
        attempt = str(self.attempt)

        generation = self.generation

        outcome = self.outcome.value

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "attempt": attempt,
                "generation": generation,
                "outcome": outcome,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        attempt = UUID(d.pop("attempt"))

        generation = d.pop("generation")

        outcome = ObservationNodeValueOutcome(d.pop("outcome"))

        observation_node_value = cls(
            attempt=attempt,
            generation=generation,
            outcome=outcome,
        )

        return observation_node_value
