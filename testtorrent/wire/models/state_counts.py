from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="StateCounts")


@_attrs_define
class StateCounts:
    """
    Attributes:
        discover (int):
        blocked (int):
        runnable (int):
        satisfied (int):
        failed (int):
    """

    discover: int
    blocked: int
    runnable: int
    satisfied: int
    failed: int

    def to_dict(self) -> dict[str, Any]:
        discover = self.discover

        blocked = self.blocked

        runnable = self.runnable

        satisfied = self.satisfied

        failed = self.failed

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "discover": discover,
                "blocked": blocked,
                "runnable": runnable,
                "satisfied": satisfied,
                "failed": failed,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        discover = d.pop("discover")

        blocked = d.pop("blocked")

        runnable = d.pop("runnable")

        satisfied = d.pop("satisfied")

        failed = d.pop("failed")

        state_counts = cls(
            discover=discover,
            blocked=blocked,
            runnable=runnable,
            satisfied=satisfied,
            failed=failed,
        )

        return state_counts
