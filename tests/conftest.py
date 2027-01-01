"""The real server of compose.yaml and small graphs opened on it; no double of the server."""

import hashlib
import importlib
import json
import os
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass

import pytest

from testtorrent.ensure import connect, ensure, open_as
from testtorrent.types import JSON, Fact
from testtorrent.wire import AuthenticatedClient


@dataclass(frozen=True)
class Served:
    url: str
    key: str


@dataclass(frozen=True)
class World:
    """One active run over one input file and a few call questions of its own."""

    client: AuthenticatedClient
    run: str
    root: str
    goals: str
    questions: tuple[str, ...]
    facts: tuple[Fact, ...]
    slot: str
    digest: str
    name: Callable[[str], str]

    def fact(self, kind: str, value: Mapping[str, JSON], edges: Mapping[str, str]) -> Fact:
        return _fact(self.name, kind, value, edges)


def _fact(
    name: Callable[[str], str], kind: str, value: Mapping[str, JSON], edges: Mapping[str, str]
) -> Fact:
    listed = [{"role": role, "target": edges[role]} for role in sorted(edges)]
    named = json.loads(name(json.dumps({"kind": kind, "value": value, "edges": listed})))
    node = named["node"]
    return Fact(named["id"], json.loads(node) if isinstance(node, str) else node)


@pytest.fixture(scope="session")
def server() -> Served:
    url = os.environ.get("TESTTORRENT_URL")
    key = os.environ.get("TESTTORRENT_API_KEY")
    if not url or not key:
        pytest.fail("no server: run these tests through tests/compose.yaml")
    return Served(url, key)


@pytest.fixture
def client(server: Served) -> AuthenticatedClient:
    return connect(server.url, server.key)


@pytest.fixture
def native_name() -> Callable[[str], str]:
    return importlib.import_module("testtorrent._native").name


def graph(name: Callable[[str], str], count: int) -> tuple[list[Fact], str, str, list[str], str, str]:
    """Facts children first, root, goals, questions, slot and digest; unique on every call."""
    slot = f"file:{uuid.uuid4().hex}.py"
    digest = hashlib.sha256(slot.encode()).hexdigest()
    value = {"slot": slot, "type": "file", "presence": "present", "digest": digest}
    leaf = _fact(name, "input", value, {})
    root = _fact(name, "group", {"purpose": "input", "count": 1}, {slot: leaf.id})
    questions = [
        _fact(
            name,
            "question",
            {
                "rule": "testtorrent.call",
                "ruleVersion": "1",
                "phase": "body",
                "parameters": {"file": slot[5:], "name": f"test_{number}"},
                "outputs": {},
            },
            {},
        )
        for number in range(count)
    ]
    members = {f"{number:04x}": q.id for number, q in enumerate(questions)}
    goals = _fact(name, "group", {"purpose": "goals", "count": count}, members)
    facts = [leaf, root, *questions, goals]
    return facts, root.id, goals.id, [q.id for q in questions], slot, digest


@pytest.fixture
def open_world(client: AuthenticatedClient, native_name: Callable[[str], str]) -> Callable[[int], World]:
    def opened(count: int = 2) -> World:
        facts, root, goals, questions, slot, digest = graph(native_name, count)
        run = str(uuid.uuid4())
        open_as(client, run, root, goals, "tests", "")
        ensure(client, run, facts)
        return World(
            client, run, root, goals, tuple(questions), tuple(facts), slot, digest, native_name
        )

    return opened
