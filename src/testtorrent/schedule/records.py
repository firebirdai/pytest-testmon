"""What is kept in the store and under which names: record texts, and the reading of them.

A record names the group of dependencies its test shares with others (testmon's dependency set, named by
its content), then holds the test's own part with the fingerprint it was observed under.
"""

import json
import uuid
from dataclasses import dataclass

from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.selection_testmon import Selection

from .store import MOST, Store

Deps = dict[str, list[int]]
_FINGERPRINT = ""  # no file has this name


def name_of_all_passed(path: str) -> str:
    """The name under which all tests of a file are proved together."""
    return f"{path}::<all passed>"


def name_of(part: str) -> str:
    """The name of a group: a UUID computed from its content (RFC 9562, version 5)."""
    return uuid.uuid5(uuid.NAMESPACE_OID, part).hex


def encode(deps: Deps) -> str:
    """One canonical text per set of dependencies."""
    return json.dumps(deps, sort_keys=True, separators=(",", ":"))


def body_of(group: str, own: Deps, fingerprint: str) -> str:
    """A record: the group's name, then the test's own part with the fingerprint it was observed under."""
    return f"{group}\n{encode(own | {_FINGERPRINT: fingerprint})}"


def fingerprint_in(text: str) -> str | None:
    """The fingerprint a record names, read without computing anything."""
    try:
        return json.loads(text.partition("\n")[2]).get(_FINGERPRINT)
    except (ValueError, AttributeError):
        return None


def _names_in(text: str) -> tuple[str, ...]:
    """Every group a record names."""
    return tuple(filter(None, text.partition("\n")[0].split(",")))


def resolve(text: str, groups: dict[str, str]) -> Deps | None:
    """Everything one record names, or None when it cannot be read in full."""
    try:
        found: Deps = json.loads(text.partition("\n")[2])
        found.pop(_FINGERPRINT, None)
        for name in _names_in(text):
            found |= json.loads(groups[name])
        return found
    except (KeyError, ValueError, TypeError):
        return None


@dataclass(frozen=True, slots=True)
class Fetched:
    """The records of some tests and the groups they name."""

    records: dict[str, list[str]]
    groups: dict[str, str]
    answered: bool  # False: a request got no reply


def fetch(store: Store, tests: list[str]) -> Fetched:
    """The records of these tests, then the groups they name; one the store lacks leaves its test to run."""
    records: dict[str, list[str]] = {}
    groups: dict[str, str] = {}
    answered = True

    def receive(asked: list[str], wanted: list[str]) -> None:
        nonlocal answered
        reply = store.records(asked, wanted)
        if reply is None:
            answered = False
            return
        records.update({test: found for test, found in zip(asked, reply.records) if found})
        groups.update(reply.shared.additional_properties)

    for start in range(0, len(tests), MOST):
        receive(tests[start : start + MOST], [])
    wanted = list(dict.fromkeys(name for found in records.values() for text in found for name in _names_in(text)))
    for start in range(0, len(wanted), MOST):
        receive(tests if len(tests) == 1 else [], wanted[start : start + MOST])  # a worker names its one test
    return Fetched(records, groups, answered)


def failed_proofs(path: str, records: list[str], content: str, selection: Selection) -> list[Proof]:
    """A failure of one test, said of its file: `failed` at every recorded fingerprint that is current."""
    found = []
    for text in records:
        try:
            fingerprint = selection.whole(json.loads(text)["deps"], content)
        except (ValueError, KeyError, TypeError, AttributeError):
            continue  # the decision cannot read it either
        if fingerprint is not None:
            found.append(Proof(name_of_all_passed(path), fingerprint, ProofVerdict("failed")))
    return found
