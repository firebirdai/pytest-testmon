"""Observation bodies: the name of the group a test shares with others, then its own part.

testmon's dependency set (what a test depends on without executing it) is equal for many tests.
It is the group: named by its content and published once.
"""

import json
import uuid

Deps = dict[str, list[int]]
_MOST_GROUPS = 256  # many tests share a group, so a few stay at hand


def name_of(part: str) -> str:
    """The name of a group: a UUID computed from its content (RFC 9562, version 5)."""
    return uuid.uuid5(uuid.NAMESPACE_OID, part).hex


def encode(deps: Deps) -> str:
    """One canonical text per set of dependencies."""
    return json.dumps(deps, sort_keys=True, separators=(",", ":"))


def names_in(text: str) -> tuple[str, ...]:
    """Every shared part a body names."""
    return tuple(filter(None, text.partition("\n")[0].split(",")))


class Fetched:
    """Observation bodies and groups this job got from the store."""

    def __init__(self):
        self.bodies: dict[str, list[str]] = {}
        self.parts: dict[str, str] = {}

    def forget(self) -> None:
        """Drop the observations; keep at most the newest groups."""
        self.bodies.clear()
        for name in list(self.parts)[:-_MOST_GROUPS]:
            del self.parts[name]

    def wanted(self) -> list[str]:
        """Names of groups that a body mentions and this job does not hold."""
        names = (name for found in self.bodies.values() for text in found for name in names_in(text))
        return [name for name in dict.fromkeys(names) if name not in self.parts]

    def resolve(self, text: str) -> Deps | None:
        """Everything one observation names, or None when it cannot be read in full."""
        try:
            found: Deps = json.loads(text.partition("\n")[2])
            for name in names_in(text):
                found |= json.loads(self.parts[name])
            return found
        except (KeyError, ValueError, TypeError):
            return None
