"""The question facts of one file and its tests, and the group a discovery answers with."""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from testtorrent.types import JSON, Fact, Question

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
    return named(name, "question", value, [])


def for_test(name: Names, file: str, test: str) -> OfTest:
    def question(rule: str, phase: str, edges: list[JSON]) -> Fact:
        value: dict[str, JSON] = {
            "outputs": {},
            "parameters": {"file": file, "test": test},
            "phase": phase,
            "rule": f"testtorrent.{rule}",
            "ruleVersion": "1",
        }
        return named(name, "question", value, edges)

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
    group = named(name, "group", {"purpose": "goals", "count": len(edges)}, edges)
    value: dict[str, JSON] = {
        "output": "goals",
        "type": "question-group",
        "digest": group.id,
    }
    answer = named(name, "answer", value, [{"role": "value", "target": group.id}])
    return (*questions, group, answer)


def named(name: Names, kind: str, value: Mapping[str, JSON], edges: Sequence[JSON]) -> Fact:
    """A fact named by its content."""
    held = json.loads(name(json.dumps({"kind": kind, "value": value, "edges": list(edges)})))
    node = held["node"]
    return Fact(held["id"], json.loads(node) if isinstance(node, str) else node)


def question_of(id: str, node: Mapping[str, JSON]) -> Question:
    match node:
        case {
            "value": {"rule": str(rule), "phase": str(phase), "parameters": dict(parameters)},
            "edges": list(edges),
        }:
            targets = {
                str(edge["role"]): str(edge["target"]) for edge in edges if isinstance(edge, dict)
            }
            return Question(id, rule, phase, parameters, targets)
        case _:
            raise ValueError(f"not a question fact: {id}")
