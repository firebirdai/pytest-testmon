from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.run_request_metadata import RunRequestMetadata


T = TypeVar("T", bound="RunRequest")


@_attrs_define
class RunRequest:
    """
    Attributes:
        input_ (str):
        goals (str):
        environment (str):
        metadata (RunRequestMetadata | Unset):
        keep (str | Unset): A kept line, for example main. The newest closed run of this name keeps its graph until a
            newer one closes.
        base (str | Unset):
    """

    input_: str
    goals: str
    environment: str
    metadata: RunRequestMetadata | Unset = UNSET
    keep: str | Unset = UNSET
    base: str | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        input_ = self.input_

        goals = self.goals

        environment = self.environment

        metadata: dict[str, Any] | Unset = UNSET
        if not isinstance(self.metadata, Unset):
            metadata = self.metadata.to_dict()

        keep = self.keep

        base = self.base

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "input": input_,
                "goals": goals,
                "environment": environment,
            }
        )
        if metadata is not UNSET:
            field_dict["metadata"] = metadata
        if keep is not UNSET:
            field_dict["keep"] = keep
        if base is not UNSET:
            field_dict["base"] = base

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.run_request_metadata import RunRequestMetadata

        d = dict(src_dict)
        input_ = d.pop("input")

        goals = d.pop("goals")

        environment = d.pop("environment")

        _metadata = d.pop("metadata", UNSET)
        metadata: RunRequestMetadata | Unset
        if isinstance(_metadata, Unset):
            metadata = UNSET
        else:
            metadata = RunRequestMetadata.from_dict(_metadata)

        keep = d.pop("keep", UNSET)

        base = d.pop("base", UNSET)

        run_request = cls(
            input_=input_,
            goals=goals,
            environment=environment,
            metadata=metadata,
            keep=keep,
            base=base,
        )

        return run_request
