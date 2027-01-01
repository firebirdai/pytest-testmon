from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

T = TypeVar("T", bound="GetApiStatusResponse200NamespacesItem")


@_attrs_define
class GetApiStatusResponse200NamespacesItem:
    """
    Attributes:
        id (int):
        environment (str):
        python (str):
        package_fingerprint (str):
        packages (list[str]):
        completed_tests (int):
    """

    id: int
    environment: str
    python: str
    package_fingerprint: str
    packages: list[str]
    completed_tests: int
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        id = self.id

        environment = self.environment

        python = self.python

        package_fingerprint = self.package_fingerprint

        packages = self.packages

        completed_tests = self.completed_tests

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "id": id,
                "environment": environment,
                "python": python,
                "package_fingerprint": package_fingerprint,
                "packages": packages,
                "completed_tests": completed_tests,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        id = d.pop("id")

        environment = d.pop("environment")

        python = d.pop("python")

        package_fingerprint = d.pop("package_fingerprint")

        packages = cast(list[str], d.pop("packages"))

        completed_tests = d.pop("completed_tests")

        get_api_status_response_200_namespaces_item = cls(
            id=id,
            environment=environment,
            python=python,
            package_fingerprint=package_fingerprint,
            packages=packages,
            completed_tests=completed_tests,
        )

        get_api_status_response_200_namespaces_item.additional_properties = d
        return get_api_status_response_200_namespaces_item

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
