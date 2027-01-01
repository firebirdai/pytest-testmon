from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar
from uuid import UUID

from attrs import define as _attrs_define

from ..models.run_receipt_state import RunReceiptState
from ..types import UNSET, Unset

T = TypeVar("T", bound="RunReceipt")


@_attrs_define
class RunReceipt:
    """
    Attributes:
        run (UUID):
        input_ (str):
        state (RunReceiptState):
        plan (str | Unset):
        event_cursor (str | Unset):
        digest_key (str | Unset): A secret of the project, the same for every run of it and returned only to a holder of
            the project's key. A bind.process answer's digest is HMAC-SHA-256 with it.
    """

    run: UUID
    input_: str
    state: RunReceiptState
    plan: str | Unset = UNSET
    event_cursor: str | Unset = UNSET
    digest_key: str | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        run = str(self.run)

        input_ = self.input_

        state = self.state.value

        plan = self.plan

        event_cursor = self.event_cursor

        digest_key = self.digest_key

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "run": run,
                "input": input_,
                "state": state,
            }
        )
        if plan is not UNSET:
            field_dict["plan"] = plan
        if event_cursor is not UNSET:
            field_dict["eventCursor"] = event_cursor
        if digest_key is not UNSET:
            field_dict["digestKey"] = digest_key

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        run = UUID(d.pop("run"))

        input_ = d.pop("input")

        state = RunReceiptState(d.pop("state"))

        plan = d.pop("plan", UNSET)

        event_cursor = d.pop("eventCursor", UNSET)

        digest_key = d.pop("digestKey", UNSET)

        run_receipt = cls(
            run=run,
            input_=input_,
            state=state,
            plan=plan,
            event_cursor=event_cursor,
            digest_key=digest_key,
        )

        return run_receipt
