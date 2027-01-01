from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

T = TypeVar("T", bound="GetHealthResponse503")


@_attrs_define
class GetHealthResponse503:
    """
    Attributes:
        ok (bool):
        pid (int):
        instance_id (str):
        requests (int):
        failures (int):
        pending_requests (int):
        queued_bytes (int):
        worker_failed (bool):
        read_workers (int):
    """

    ok: bool
    pid: int
    instance_id: str
    requests: int
    failures: int
    pending_requests: int
    queued_bytes: int
    worker_failed: bool
    read_workers: int
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        ok = self.ok

        pid = self.pid

        instance_id = self.instance_id

        requests = self.requests

        failures = self.failures

        pending_requests = self.pending_requests

        queued_bytes = self.queued_bytes

        worker_failed = self.worker_failed

        read_workers = self.read_workers

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "ok": ok,
                "pid": pid,
                "instance_id": instance_id,
                "requests": requests,
                "failures": failures,
                "pending_requests": pending_requests,
                "queued_bytes": queued_bytes,
                "worker_failed": worker_failed,
                "read_workers": read_workers,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        ok = d.pop("ok")

        pid = d.pop("pid")

        instance_id = d.pop("instance_id")

        requests = d.pop("requests")

        failures = d.pop("failures")

        pending_requests = d.pop("pending_requests")

        queued_bytes = d.pop("queued_bytes")

        worker_failed = d.pop("worker_failed")

        read_workers = d.pop("read_workers")

        get_health_response_503 = cls(
            ok=ok,
            pid=pid,
            instance_id=instance_id,
            requests=requests,
            failures=failures,
            pending_requests=pending_requests,
            queued_bytes=queued_bytes,
            worker_failed=worker_failed,
            read_workers=read_workers,
        )

        get_health_response_503.additional_properties = d
        return get_health_response_503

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
