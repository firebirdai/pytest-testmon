from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

T = TypeVar("T", bound="GetApiStatusResponse200Status")


@_attrs_define
class GetApiStatusResponse200Status:
    """
    Attributes:
        namespaces (int):
        executions (int):
        observations (int):
        completed_tests (int):
        schema_version (int):
        snapshots (int):
        results (int):
        pruned_executions (int):
        detailed_finished_executions (int):
    """

    namespaces: int
    executions: int
    observations: int
    completed_tests: int
    schema_version: int
    snapshots: int
    results: int
    pruned_executions: int
    detailed_finished_executions: int
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        namespaces = self.namespaces

        executions = self.executions

        observations = self.observations

        completed_tests = self.completed_tests

        schema_version = self.schema_version

        snapshots = self.snapshots

        results = self.results

        pruned_executions = self.pruned_executions

        detailed_finished_executions = self.detailed_finished_executions

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "namespaces": namespaces,
                "executions": executions,
                "observations": observations,
                "completed_tests": completed_tests,
                "schema_version": schema_version,
                "snapshots": snapshots,
                "results": results,
                "pruned_executions": pruned_executions,
                "detailed_finished_executions": detailed_finished_executions,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        namespaces = d.pop("namespaces")

        executions = d.pop("executions")

        observations = d.pop("observations")

        completed_tests = d.pop("completed_tests")

        schema_version = d.pop("schema_version")

        snapshots = d.pop("snapshots")

        results = d.pop("results")

        pruned_executions = d.pop("pruned_executions")

        detailed_finished_executions = d.pop("detailed_finished_executions")

        get_api_status_response_200_status = cls(
            namespaces=namespaces,
            executions=executions,
            observations=observations,
            completed_tests=completed_tests,
            schema_version=schema_version,
            snapshots=snapshots,
            results=results,
            pruned_executions=pruned_executions,
            detailed_finished_executions=detailed_finished_executions,
        )

        get_api_status_response_200_status.additional_properties = d
        return get_api_status_response_200_status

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
