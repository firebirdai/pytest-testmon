from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

from ..types import UNSET, Unset

if TYPE_CHECKING:
    from ..models.plan_summary_rules import PlanSummaryRules


T = TypeVar("T", bound="PlanSummary")


@_attrs_define
class PlanSummary:
    """
    Attributes:
        discover (int):
        blocked (int):
        runnable (int):
        satisfied (int):
        failed (int):
        rules (PlanSummaryRules | Unset): The same counts for each rule name in the plan.
    """

    discover: int
    blocked: int
    runnable: int
    satisfied: int
    failed: int
    rules: PlanSummaryRules | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        discover = self.discover

        blocked = self.blocked

        runnable = self.runnable

        satisfied = self.satisfied

        failed = self.failed

        rules: dict[str, Any] | Unset = UNSET
        if not isinstance(self.rules, Unset):
            rules = self.rules.to_dict()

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
        if rules is not UNSET:
            field_dict["rules"] = rules

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.plan_summary_rules import PlanSummaryRules

        d = dict(src_dict)
        discover = d.pop("discover")

        blocked = d.pop("blocked")

        runnable = d.pop("runnable")

        satisfied = d.pop("satisfied")

        failed = d.pop("failed")

        _rules = d.pop("rules", UNSET)
        rules: PlanSummaryRules | Unset
        if isinstance(_rules, Unset):
            rules = UNSET
        else:
            rules = PlanSummaryRules.from_dict(_rules)

        plan_summary = cls(
            discover=discover,
            blocked=blocked,
            runnable=runnable,
            satisfied=satisfied,
            failed=failed,
            rules=rules,
        )

        return plan_summary
