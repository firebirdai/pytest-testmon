from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.get_api_status_response_200_runs_item_activity_type_0 import (
        GetApiStatusResponse200RunsItemActivityType0,
    )
    from ..models.get_api_status_response_200_runs_item_metadata import (
        GetApiStatusResponse200RunsItemMetadata,
    )


T = TypeVar("T", bound="GetApiStatusResponse200RunsItem")


@_attrs_define
class GetApiStatusResponse200RunsItem:
    """
    Attributes:
        id (int):
        namespace_id (int):
        environment (str):
        metadata (GetApiStatusResponse200RunsItemMetadata):
        created_at (str):
        finished_at (None | str):
        duration (float | None):
        last_seen_at (None | str):
        activity (GetApiStatusResponse200RunsItemActivityType0 | None):
        completed_tests (int):
        failed_tests (int):
        total_tests (int):
        pruned (bool):
    """

    id: int
    namespace_id: int
    environment: str
    metadata: GetApiStatusResponse200RunsItemMetadata
    created_at: str
    finished_at: None | str
    duration: float | None
    last_seen_at: None | str
    activity: GetApiStatusResponse200RunsItemActivityType0 | None
    completed_tests: int
    failed_tests: int
    total_tests: int
    pruned: bool
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        from ..models.get_api_status_response_200_runs_item_activity_type_0 import (
            GetApiStatusResponse200RunsItemActivityType0,
        )

        id = self.id

        namespace_id = self.namespace_id

        environment = self.environment

        metadata = self.metadata.to_dict()

        created_at = self.created_at

        finished_at: None | str
        finished_at = self.finished_at

        duration: float | None
        duration = self.duration

        last_seen_at: None | str
        last_seen_at = self.last_seen_at

        activity: dict[str, Any] | None
        if isinstance(self.activity, GetApiStatusResponse200RunsItemActivityType0):
            activity = self.activity.to_dict()
        else:
            activity = self.activity

        completed_tests = self.completed_tests

        failed_tests = self.failed_tests

        total_tests = self.total_tests

        pruned = self.pruned

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "id": id,
                "namespace_id": namespace_id,
                "environment": environment,
                "metadata": metadata,
                "created_at": created_at,
                "finished_at": finished_at,
                "duration": duration,
                "last_seen_at": last_seen_at,
                "activity": activity,
                "completed_tests": completed_tests,
                "failed_tests": failed_tests,
                "total_tests": total_tests,
                "pruned": pruned,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.get_api_status_response_200_runs_item_activity_type_0 import (
            GetApiStatusResponse200RunsItemActivityType0,
        )
        from ..models.get_api_status_response_200_runs_item_metadata import (
            GetApiStatusResponse200RunsItemMetadata,
        )

        d = dict(src_dict)
        id = d.pop("id")

        namespace_id = d.pop("namespace_id")

        environment = d.pop("environment")

        metadata = GetApiStatusResponse200RunsItemMetadata.from_dict(d.pop("metadata"))

        created_at = d.pop("created_at")

        def _parse_finished_at(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        finished_at = _parse_finished_at(d.pop("finished_at"))

        def _parse_duration(data: object) -> float | None:
            if data is None:
                return data
            return cast(float | None, data)

        duration = _parse_duration(d.pop("duration"))

        def _parse_last_seen_at(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        last_seen_at = _parse_last_seen_at(d.pop("last_seen_at"))

        def _parse_activity(
            data: object,
        ) -> GetApiStatusResponse200RunsItemActivityType0 | None:
            if data is None:
                return data
            try:
                if not isinstance(data, dict):
                    raise TypeError()
                activity_type_0 = (
                    GetApiStatusResponse200RunsItemActivityType0.from_dict(data)
                )

                return activity_type_0
            except (TypeError, ValueError, AttributeError, KeyError):
                pass
            return cast(GetApiStatusResponse200RunsItemActivityType0 | None, data)

        activity = _parse_activity(d.pop("activity"))

        completed_tests = d.pop("completed_tests")

        failed_tests = d.pop("failed_tests")

        total_tests = d.pop("total_tests")

        pruned = d.pop("pruned")

        get_api_status_response_200_runs_item = cls(
            id=id,
            namespace_id=namespace_id,
            environment=environment,
            metadata=metadata,
            created_at=created_at,
            finished_at=finished_at,
            duration=duration,
            last_seen_at=last_seen_at,
            activity=activity,
            completed_tests=completed_tests,
            failed_tests=failed_tests,
            total_tests=total_tests,
            pruned=pruned,
        )

        get_api_status_response_200_runs_item.additional_properties = d
        return get_api_status_response_200_runs_item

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
