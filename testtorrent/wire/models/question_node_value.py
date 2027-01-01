from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.question_node_value_phase import QuestionNodeValuePhase

if TYPE_CHECKING:
    from ..models.question_node_value_outputs import QuestionNodeValueOutputs
    from ..models.question_node_value_parameters import QuestionNodeValueParameters


T = TypeVar("T", bound="QuestionNodeValue")


@_attrs_define
class QuestionNodeValue:
    """The server reads three rules. bind.process, phase setup, parameters {"slot": name}, outputs {"value": "value-
    digest"}: what a run's process has for a name outside the root; its answer belongs to the run that made it. The
    answer's digest is HMAC-SHA-256 with digestKey of the byte 1 followed by the value, or of the byte 0 when the name
    has none; a file: value is the file's bytes; a listing: value is the canonical JSON (RFC 8785) of the sorted names
    of the directory's entries. split.python and split.config, phase intermediate, one edge content: the names inside a
    file's content.

        Attributes:
            rule (str):
            rule_version (str):
            phase (QuestionNodeValuePhase):
            parameters (QuestionNodeValueParameters):
            outputs (QuestionNodeValueOutputs):
    """

    rule: str
    rule_version: str
    phase: QuestionNodeValuePhase
    parameters: QuestionNodeValueParameters
    outputs: QuestionNodeValueOutputs

    def to_dict(self) -> dict[str, Any]:
        rule = self.rule

        rule_version = self.rule_version

        phase = self.phase.value

        parameters = self.parameters.to_dict()

        outputs = self.outputs.to_dict()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "rule": rule,
                "ruleVersion": rule_version,
                "phase": phase,
                "parameters": parameters,
                "outputs": outputs,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.question_node_value_outputs import QuestionNodeValueOutputs
        from ..models.question_node_value_parameters import QuestionNodeValueParameters

        d = dict(src_dict)
        rule = d.pop("rule")

        rule_version = d.pop("ruleVersion")

        phase = QuestionNodeValuePhase(d.pop("phase"))

        parameters = QuestionNodeValueParameters.from_dict(d.pop("parameters"))

        outputs = QuestionNodeValueOutputs.from_dict(d.pop("outputs"))

        question_node_value = cls(
            rule=rule,
            rule_version=rule_version,
            phase=phase,
            parameters=parameters,
            outputs=outputs,
        )

        return question_node_value
