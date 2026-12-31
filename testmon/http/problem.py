from collections.abc import Mapping
from dataclasses import dataclass
from testmon.graph import ProtocolError, T
from typing import Generic


@dataclass(frozen=True, slots=True)
class Page(Generic[T]):
    """One page of an ordered collection and its continuation position."""

    data: tuple[T, ...]
    next_cursor: str | None

    @classmethod
    def parse(cls, raw: object) -> "Page[dict]":
        if not isinstance(raw, dict) or raw.keys() != {"data", "meta"}:
            raise ProtocolError("expected a Page with data and meta")
        data, meta = raw["data"], raw["meta"]
        if (
            not isinstance(data, list)
            or not isinstance(meta, dict)
            or meta.keys() != {"nextCursor"}
            or (
                meta["nextCursor"] is not None
                and not isinstance(meta["nextCursor"], str)
            )
        ):
            raise ProtocolError("invalid Page data or continuation cursor")
        return cls(tuple(data), meta["nextCursor"])


@dataclass(frozen=True, slots=True)
class Problem:
    """A structured HTTP error. Type and status, rather than detail, drive retries."""

    type: str
    title: str
    status: int
    detail: str
    extensions: Mapping[str, object]

    @classmethod
    def parse(cls, raw: object, status: int) -> "Problem":
        if not isinstance(raw, dict) or (
            raw.get("status") != status
            or type(raw.get("status")) is not int
            or any(
                not isinstance(raw.get(field), str)
                for field in ("type", "title", "detail")
            )
        ):
            raise ProtocolError(f"HTTP {status} did not carry an API Problem")
        core = {"type", "title", "status", "detail"}
        return cls(
            raw["type"],
            raw["title"],
            status,
            raw["detail"],
            {key: value for key, value in raw.items() if key not in core},
        )
