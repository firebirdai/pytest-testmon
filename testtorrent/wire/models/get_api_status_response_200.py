from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.get_api_status_response_200_namespaces_item import (
        GetApiStatusResponse200NamespacesItem,
    )
    from ..models.get_api_status_response_200_project import (
        GetApiStatusResponse200Project,
    )
    from ..models.get_api_status_response_200_runs_item import (
        GetApiStatusResponse200RunsItem,
    )
    from ..models.get_api_status_response_200_status import (
        GetApiStatusResponse200Status,
    )


T = TypeVar("T", bound="GetApiStatusResponse200")


@_attrs_define
class GetApiStatusResponse200:
    """
    Attributes:
        project (GetApiStatusResponse200Project):
        status (GetApiStatusResponse200Status):
        runs (list[GetApiStatusResponse200RunsItem]):
        namespaces (list[GetApiStatusResponse200NamespacesItem]):
        server_time (str):
    """

    project: GetApiStatusResponse200Project
    status: GetApiStatusResponse200Status
    runs: list[GetApiStatusResponse200RunsItem]
    namespaces: list[GetApiStatusResponse200NamespacesItem]
    server_time: str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        project = self.project.to_dict()

        status = self.status.to_dict()

        runs = []
        for runs_item_data in self.runs:
            runs_item = runs_item_data.to_dict()
            runs.append(runs_item)

        namespaces = []
        for namespaces_item_data in self.namespaces:
            namespaces_item = namespaces_item_data.to_dict()
            namespaces.append(namespaces_item)

        server_time = self.server_time

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "project": project,
                "status": status,
                "runs": runs,
                "namespaces": namespaces,
                "server_time": server_time,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.get_api_status_response_200_namespaces_item import (
            GetApiStatusResponse200NamespacesItem,
        )
        from ..models.get_api_status_response_200_project import (
            GetApiStatusResponse200Project,
        )
        from ..models.get_api_status_response_200_runs_item import (
            GetApiStatusResponse200RunsItem,
        )
        from ..models.get_api_status_response_200_status import (
            GetApiStatusResponse200Status,
        )

        d = dict(src_dict)
        project = GetApiStatusResponse200Project.from_dict(d.pop("project"))

        status = GetApiStatusResponse200Status.from_dict(d.pop("status"))

        runs = []
        _runs = d.pop("runs")
        for runs_item_data in _runs:
            runs_item = GetApiStatusResponse200RunsItem.from_dict(runs_item_data)

            runs.append(runs_item)

        namespaces = []
        _namespaces = d.pop("namespaces")
        for namespaces_item_data in _namespaces:
            namespaces_item = GetApiStatusResponse200NamespacesItem.from_dict(
                namespaces_item_data
            )

            namespaces.append(namespaces_item)

        server_time = d.pop("server_time")

        get_api_status_response_200 = cls(
            project=project,
            status=status,
            runs=runs,
            namespaces=namespaces,
            server_time=server_time,
        )

        get_api_status_response_200.additional_properties = d
        return get_api_status_response_200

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
