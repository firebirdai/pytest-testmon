from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.plan_fragment_state import PlanFragmentState
from ..types import UNSET, Unset

T = TypeVar("T", bound="PlanFragment")


@_attrs_define
class PlanFragment:
    """
    Attributes:
        question (str):
        state (PlanFragmentState):
        dependencies (str):
        answer (str | Unset):
        evidence (str | Unset):
        active (bool | Unset):
    """

    question: str
    state: PlanFragmentState
    dependencies: str
    answer: str | Unset = UNSET
    evidence: str | Unset = UNSET
    active: bool | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        question = self.question

        state = self.state.value

        dependencies = self.dependencies

        answer = self.answer

        evidence = self.evidence

        active = self.active

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "question": question,
                "state": state,
                "dependencies": dependencies,
            }
        )
        if answer is not UNSET:
            field_dict["answer"] = answer
        if evidence is not UNSET:
            field_dict["evidence"] = evidence
        if active is not UNSET:
            field_dict["active"] = active

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        question = d.pop("question")

        state = PlanFragmentState(d.pop("state"))

        dependencies = d.pop("dependencies")

        answer = d.pop("answer", UNSET)

        evidence = d.pop("evidence", UNSET)

        active = d.pop("active", UNSET)

        plan_fragment = cls(
            question=question,
            state=state,
            dependencies=dependencies,
            answer=answer,
            evidence=evidence,
            active=active,
        )

        return plan_fragment
