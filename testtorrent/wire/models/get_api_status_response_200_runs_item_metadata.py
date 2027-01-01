from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar, cast

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

T = TypeVar("T", bound="GetApiStatusResponse200RunsItemMetadata")


@_attrs_define
class GetApiStatusResponse200RunsItemMetadata:
    """
    Attributes:
        project_root (None | str | Unset):
        project_identity (None | str | Unset):
        source_sha (None | str | Unset):
        git_head_sha (None | str | Unset):
        agent_name (None | str | Unset):
        agent_id (None | str | Unset):
        worktree (None | str | Unset):
    """

    project_root: None | str | Unset = UNSET
    project_identity: None | str | Unset = UNSET
    source_sha: None | str | Unset = UNSET
    git_head_sha: None | str | Unset = UNSET
    agent_name: None | str | Unset = UNSET
    agent_id: None | str | Unset = UNSET
    worktree: None | str | Unset = UNSET
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        project_root: None | str | Unset
        if isinstance(self.project_root, Unset):
            project_root = UNSET
        else:
            project_root = self.project_root

        project_identity: None | str | Unset
        if isinstance(self.project_identity, Unset):
            project_identity = UNSET
        else:
            project_identity = self.project_identity

        source_sha: None | str | Unset
        if isinstance(self.source_sha, Unset):
            source_sha = UNSET
        else:
            source_sha = self.source_sha

        git_head_sha: None | str | Unset
        if isinstance(self.git_head_sha, Unset):
            git_head_sha = UNSET
        else:
            git_head_sha = self.git_head_sha

        agent_name: None | str | Unset
        if isinstance(self.agent_name, Unset):
            agent_name = UNSET
        else:
            agent_name = self.agent_name

        agent_id: None | str | Unset
        if isinstance(self.agent_id, Unset):
            agent_id = UNSET
        else:
            agent_id = self.agent_id

        worktree: None | str | Unset
        if isinstance(self.worktree, Unset):
            worktree = UNSET
        else:
            worktree = self.worktree

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({})
        if project_root is not UNSET:
            field_dict["project_root"] = project_root
        if project_identity is not UNSET:
            field_dict["project_identity"] = project_identity
        if source_sha is not UNSET:
            field_dict["source_sha"] = source_sha
        if git_head_sha is not UNSET:
            field_dict["git_head_sha"] = git_head_sha
        if agent_name is not UNSET:
            field_dict["agent_name"] = agent_name
        if agent_id is not UNSET:
            field_dict["agent_id"] = agent_id
        if worktree is not UNSET:
            field_dict["worktree"] = worktree

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)

        def _parse_project_root(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        project_root = _parse_project_root(d.pop("project_root", UNSET))

        def _parse_project_identity(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        project_identity = _parse_project_identity(d.pop("project_identity", UNSET))

        def _parse_source_sha(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        source_sha = _parse_source_sha(d.pop("source_sha", UNSET))

        def _parse_git_head_sha(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        git_head_sha = _parse_git_head_sha(d.pop("git_head_sha", UNSET))

        def _parse_agent_name(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        agent_name = _parse_agent_name(d.pop("agent_name", UNSET))

        def _parse_agent_id(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        agent_id = _parse_agent_id(d.pop("agent_id", UNSET))

        def _parse_worktree(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        worktree = _parse_worktree(d.pop("worktree", UNSET))

        get_api_status_response_200_runs_item_metadata = cls(
            project_root=project_root,
            project_identity=project_identity,
            source_sha=source_sha,
            git_head_sha=git_head_sha,
            agent_name=agent_name,
            agent_id=agent_id,
            worktree=worktree,
        )

        get_api_status_response_200_runs_item_metadata.additional_properties = d
        return get_api_status_response_200_runs_item_metadata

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
