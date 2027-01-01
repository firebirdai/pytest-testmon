"""The question facts of one file and its tests, and the group a discovery answers with."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from testtorrent.types import JSON, Fact

# `testtorrent._native.name`.
type Names = Callable[[str], str]


@dataclass(frozen=True)
class OfTest:
    setup: Fact
    call: Fact
    cleanup: Fact


def discovery(name: Names, file: str) -> Fact:
    """The same fact the ensure step names as this file's goal."""
    value: dict[str, JSON] = {
        "outputs": {"goals": "question-group"},
        "parameters": {"file": file},
        "phase": "discovery",
        "rule": "testtorrent.discover",
        "ruleVersion": "1",
    }
    return _fact(name, "question", value, [])


def for_test(name: Names, file: str, test: str) -> OfTest:
    def question(rule: str, phase: str, edges: list[JSON]) -> Fact:
        value: dict[str, JSON] = {
            "outputs": {},
            "parameters": {"file": file, "test": test},
            "phase": phase,
            "rule": f"testtorrent.{rule}",
            "ruleVersion": "1",
        }
        return _fact(name, "question", value, edges)

    setup = question("setup", "setup", [])
    requires: list[JSON] = [{"role": "requires:setup", "target": setup.id}]
    call = question("call", "execution", requires)
    return OfTest(setup, call, question("cleanup", "cleanup", requires))


def goals(name: Names, tests: Sequence[OfTest]) -> tuple[Fact, ...]:
    """The questions, their group and the answer, children first."""
    questions = [q for test in tests for q in (test.setup, test.call, test.cleanup)]
    # SHORTCUT: one group; past 128 KiB (about 1,000 questions) it needs child groups.
    edges: list[JSON] = [
        {"role": q.id, "target": q.id} for q in sorted(questions, key=lambda q: q.id)
    ]
    group = _fact(name, "group", {"purpose": "goals", "count": len(edges)}, edges)
    value: dict[str, JSON] = {
        "output": "goals",
        "type": "question-group",
        "digest": group.id,
    }
    answer = _fact(name, "answer", value, [{"role": "value", "target": group.id}])
    return (*questions, group, answer)


def _fact(name: Names, kind: str, value: dict[str, JSON], edges: list[JSON]) -> Fact:
    named = json.loads(name(json.dumps({"kind": kind, "value": value, "edges": edges})))
    node = named["node"]
    return Fact(named["id"], json.loads(node) if isinstance(node, str) else node)
