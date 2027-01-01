from __future__ import annotations

import datetime
from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

T = TypeVar("T", bound="ActivityEvent")


@_attrs_define
class ActivityEvent:
    """Advisory hint that a peer started this pending question. The question stays runnable and the hint expires without
    changing evidence.

        Attributes:
            question (str):
            expires_at (datetime.datetime):
    """

    question: str
    expires_at: datetime.datetime

    def to_dict(self) -> dict[str, Any]:
        question = self.question

        expires_at = self.expires_at.isoformat()

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "question": question,
                "expiresAt": expires_at,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        question = d.pop("question")

        expires_at = datetime.datetime.fromisoformat(d.pop("expiresAt"))

        activity_event = cls(
            question=question,
            expires_at=expires_at,
        )

        return activity_event
