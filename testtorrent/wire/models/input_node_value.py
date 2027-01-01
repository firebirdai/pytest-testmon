from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Self, TypeVar

from attrs import define as _attrs_define

from ..models.input_node_value_presence import InputNodeValuePresence
from ..types import UNSET, Unset

T = TypeVar("T", bound="InputNodeValue")


@_attrs_define
class InputNodeValue:
    """A present input supplies digest. A file input's digest is the SHA-256 of its bytes. A directory in the root is an
    input of type directory, slot listing:<directory>, whose digest is the SHA-256 of the canonical JSON (RFC 8785) of
    the sorted names of all its entries, a subdirectory's name ending in /. Absence has no digest. An unresolved input
    is not observed absence. A name the client leaves out of the root is an input with presence withheld and no digest.
    A file: or listing: name with no input is absent when the root holds its parent directory's listing (the top
    directory is listing:.); with neither, the parent's own name is looked at the same way. A withheld name and a path
    under a withheld directory, an env: name and a package: name match nothing until the run binds them. The slot
    answer:<question id>, whose digest is the one output's digest, or with several the SHA-256 of the canonical JSON of
    the outputs' digests keyed by output name, or with none the SHA-256 of the canonical JSON of {"dependencies": <id of
    the observation's dependencies group>, "outcome": <its outcome>} taken from the standing observation, names another
    question's answer as a dependency: a changed answer changes it, and a question the run has no answer for matches
    nothing. Dependencies are inputs and groups of them; any other node there is refused. A listing:<directory> name is
    read from the root when the root holds the directory. The server takes the client's listing digest as it takes
    covers. A dependency on an env: or package: name is the answer slot of its bind.process question; a file: or
    listing: dependency keeps its own name.

        Attributes:
            slot (str): The input's name. A function of a file is python-function:<file>:<name>, its classes' names dotted
                before the function's; the module without its function bodies is python-function:<file>:<module>.
            type_ (str):
            presence (InputNodeValuePresence):
            digest (str | Unset):
    """

    slot: str
    type_: str
    presence: InputNodeValuePresence
    digest: str | Unset = UNSET

    def to_dict(self) -> dict[str, Any]:
        slot = self.slot

        type_ = self.type_

        presence = self.presence.value

        digest = self.digest

        field_dict: dict[str, Any] = {}

        field_dict.update(
            {
                "slot": slot,
                "type": type_,
                "presence": presence,
            }
        )
        if digest is not UNSET:
            field_dict["digest"] = digest

        return field_dict

    @classmethod
    def from_dict(cls, src_dict: Mapping[str, Any]) -> Self:
        d = dict(src_dict)
        slot = d.pop("slot")

        type_ = d.pop("type")

        presence = InputNodeValuePresence(d.pop("presence"))

        digest = d.pop("digest", UNSET)

        input_node_value = cls(
            slot=slot,
            type_=type_,
            presence=presence,
            digest=digest,
        )

        return input_node_value
