from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Self, TypeVar

from attrs import define as _attrs_define
from attrs import field as _attrs_field

if TYPE_CHECKING:
    from ..models.proof_manifest_inputs_item import ProofManifestInputsItem


T = TypeVar("T", bound="ProofManifest")


@_attrs_define
class ProofManifest:
    """
    Attributes:
        scope (str):
        fact (str):
        recipe (str):
        revision (str):
        classname (str):
        name (str):
        inputs (list[ProofManifestInputsItem]):
    """

    scope: str
    fact: str
    recipe: str
    revision: str
    classname: str
    name: str
    inputs: list[ProofManifestInputsItem]
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)

    def to_dict(self) -> dict[str, Any]:
        scope = self.scope

        fact = self.fact

        recipe = self.recipe

        revision = self.revision

        classname = self.classname

        name = self.name

        inputs = []
        for inputs_item_data in self.inputs:
            inputs_item = inputs_item_data.to_dict()
            inputs.append(inputs_item)

        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update(
            {
                "scope": scope,
                "fact": fact,
                "recipe": recipe,
                "revision": revision,
                "classname": classname,
                "name": name,
                "inputs": inputs,
            }
        )

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        from ..models.proof_manifest_inputs_item import ProofManifestInputsItem

        d = dict(src_dict)
        scope = d.pop("scope")

        fact = d.pop("fact")

        recipe = d.pop("recipe")

        revision = d.pop("revision")

        classname = d.pop("classname")

        name = d.pop("name")

        inputs = []
        _inputs = d.pop("inputs")
        for inputs_item_data in _inputs:
            inputs_item = ProofManifestInputsItem.from_dict(inputs_item_data)

            inputs.append(inputs_item)

        proof_manifest = cls(
            scope=scope,
            fact=fact,
            recipe=recipe,
            revision=revision,
            classname=classname,
            name=name,
            inputs=inputs,
        )

        proof_manifest.additional_properties = d
        return proof_manifest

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
