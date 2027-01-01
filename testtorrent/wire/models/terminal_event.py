from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.terminal_event_state import TerminalEventState

T = TypeVar("T", bound="TerminalEvent")


@_attrs_define
class TerminalEvent:
    """
    Attributes:
        state (TerminalEventState):
    """

    state: TerminalEventState

    def to_dict(self) -> dict[str, Any]:
        state = self.state.value

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "state": state,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        state = TerminalEventState(d.pop("state"))

        terminal_event = cls(
            state=state,
        )

        return terminal_event
