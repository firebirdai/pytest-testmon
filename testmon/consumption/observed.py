"""Typed JSON property resolution against an observed file snapshot."""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from testmon.graph import canonical_json


@dataclass(frozen=True, slots=True)
class FileSnapshot:
    """Bytes and a logical path from one resolved file read."""

    slot: str
    content: bytes | None

    @classmethod
    def read(cls, root: Path, path: str) -> "FileSnapshot":
        root = root.resolve()
        local = root / path
        if not local.resolve().is_relative_to(root) or Path(path).is_absolute():
            raise ValueError("file snapshot is outside its observation scope")
        try:
            return cls(path, local.read_bytes())
        except FileNotFoundError:
            return cls(path, None)


def observe_json_property(file: FileSnapshot, key: str, default: object) -> str | None:
    """Return the exact projected identity, or None for a required enclosing read.

    Presence, default and observed null are independent parts of the value.
    Compound properties use the file dependency instead.
    """
    if file.content is None or not isinstance(key, str):
        return None
    try:
        document = json.loads(file.content)
        if not isinstance(document, dict):
            return None
        value = document.get(key, default)
        if isinstance(default, (dict, list)) or isinstance(value, (dict, list)):
            return None
        identity = canonical_json(
            {
                "path": file.slot,
                "property": key,
                "default": default,
                "present": key in document,
                "value": value,
            }
        )
    except (ValueError, TypeError, RecursionError):
        return None
    return sha256(b"testmon.json-property-v1\0" + identity).hexdigest()
