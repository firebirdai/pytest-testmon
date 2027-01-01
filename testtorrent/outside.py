"""Binds and splits: what this machine has for a name outside the root, and the names inside a file."""

import ast
import configparser
import hashlib
import hmac
import importlib.metadata
import json
import os
import platform
import sys
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

from testtorrent.questions import Names, named
from testtorrent.types import JSON, Answer, Consumption, Fact, Page, Question, Server

# Names every answer consumes, so the plan asks each run to bind them.
ALWAYS_BOUND = (
    "package:cpython",
    "env:TESTTORRENT_PLATFORM",
    "env:LANG",
    "env:LC_ALL",
    "env:LC_CTYPE",
    "env:TZ",
)
# A module without its function bodies is a part of its file like a function, under CPython's name for it.
MODULE = "python-function:<module>"

type Holding = Callable[[str], Path | None]


class Outside:
    """Holds one answer per outside name or split content the plan asks for."""

    def __init__(
        self,
        server: Server,
        run: str,
        directory: Path,
        digest_key: str,
        name: Names,
        holding: Holding = lambda digest: None,
    ) -> None:
        self._server = server
        self._run = run
        self._directory = directory
        self._key = bytes.fromhex(digest_key)
        self._name = name
        self._holding = holding
        self._answered: dict[str, Answer] = {}

    def answer(self, page: Page) -> list[Answer]:
        """An answer for each bind and split the page lists."""
        ids = [x.question for x in page.listed if x.state == "runnable"]
        if not ids:
            return []
        answers: list[Answer] = []
        for question in self._server.want(self._run, ids).values():
            answer = self._answered.get(question.id)
            if answer is None:
                answer = self._establish(question)
            if answer is not None:
                self._answered[question.id] = answer
                answers.append(answer)
        return answers

    def bound(self, slot: str) -> tuple[tuple[Fact, ...], Answer]:
        """The bind question of an outside name, as the server names it, and this machine's answer."""
        value: dict[str, JSON] = {
            "outputs": {"value": "value-digest"},
            "parameters": {"slot": slot},
            "phase": "setup",
            "rule": "bind.process",
            "ruleVersion": "1",
        }
        fact = named(self._name, "question", value, [])
        answer = self._answered.get(fact.id)
        if answer is None:
            question = Question(fact.id, "bind.process", "setup", {"slot": slot})
            answer = self._answered[fact.id] = self._bind(question)
        return (fact,), answer

    def split(self, path: Path) -> tuple[tuple[Fact, ...], Answer]:
        """The split question of this file's content, its content input, and the answer."""
        data = path.read_bytes()
        content: dict[str, JSON] = {
            "slot": "content",
            "type": "file",
            "presence": "present",
            "digest": _sha256(data),
        }
        held = named(self._name, "input", content, [])
        value: dict[str, JSON] = {
            "outputs": {"names": "name-group"},
            "parameters": {},
            "phase": "intermediate",
            "rule": "split.python",
            "ruleVersion": "1",
        }
        edges: list[JSON] = [{"role": "content", "target": held.id}]
        fact = named(self._name, "question", value, edges)
        answer = self._answered.get(fact.id)
        if answer is None:
            answer = self._answered[fact.id] = self._parts(fact.id, split_python(data))
        return (held, fact), answer

    def _establish(self, question: Question) -> Answer | None:
        match question.rule:
            case "bind.process":
                return self._bind(question)
            case "split.python" | "split.config":
                return self._split(question)
            case _:
                return None

    def _bind(self, question: Question) -> Answer:
        value = _value(str(question.parameters["slot"]), self._directory)
        message = b"\x00" if value is None else b"\x01" + value
        digest = hmac.new(self._key, message, hashlib.sha256).hexdigest()
        fact = self._answer_fact("value", "value-digest", digest)
        return Answer(question.id, "pass", Consumption(), {"value": (fact,)}, asks=False)

    def _split(self, question: Question) -> Answer | None:
        content = question.edges["content"]
        node = self._server.fetch(self._run, [content])[content].node
        match node:
            case {"value": {"digest": str(digest)}}:
                path = self._holding(digest)
            case _:
                raise ValueError(f"not a content input: {content}")
        if path is None:
            return None
        data = path.read_bytes()
        if question.rule == "split.python":
            slots = split_python(data)
        else:
            slots = split_config(data, str(question.parameters["format"]))
        return self._parts(question.id, slots)

    def _parts(self, question: str, slots: dict[str, str]) -> Answer:
        """The split answer naming each part and its content."""
        inputs = {
            slot: named(self._name, 
                "input",
                {
                    "slot": slot,
                    "type": slot.partition(":")[0],
                    "presence": "present",
                    "digest": d,
                },
                [],
            )
            for slot, d in sorted(slots.items())
        }
        # SHORTCUT: one group; past 128 KiB (about 1,000 names) it needs child groups.
        edges: list[JSON] = [
            {"role": slot, "target": fact.id} for slot, fact in inputs.items()
        ]
        group = named(self._name, "group", {"purpose": "names", "count": len(inputs)}, edges)
        answer = self._answer_fact(
            "names", "name-group", group.id, [{"role": "value", "target": group.id}]
        )
        return Answer(
            question,
            "pass",
            Consumption(),
            {"names": (*inputs.values(), group, answer)},
            asks=False,
        )

    def _answer_fact(
        self, output: str, type: str, digest: str, edges: list[JSON] | None = None
    ) -> Fact:
        value: dict[str, JSON] = {"output": output, "type": type, "digest": digest}
        return named(self._name, "answer", value, edges or [])


def holding_among(files: Iterable[Path], digest: str) -> Path | None:
    """The file whose content has this digest, reading one at a time."""
    for path in files:
        if path.is_file() and _sha256(path.read_bytes()) == digest:
            return path
    return None


def split_python(content: bytes) -> dict[str, str]:
    """One digest per function and one for the module without function bodies."""
    lines = content.splitlines(keepends=True)
    slots: dict[str, str] = {}
    bodies: set[int] = set()

    def walk(body: list[ast.stmt], prefix: str) -> None:
        for node in body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)]) - 1
                slot = f"python-function:{prefix}{node.name}"
                # A name defined twice digests both definitions.
                source = slots.get(slot, "").encode() + b"".join(
                    lines[first : node.end_lineno]
                )
                slots[slot] = _sha256(source)
                # A one-line function keeps its line, so another one changes the module.
                if node.body[0].lineno > node.lineno:
                    bodies.update(
                        range(node.body[0].lineno - 1, node.end_lineno or node.lineno)
                    )
            elif isinstance(node, ast.ClassDef):
                walk(node.body, f"{prefix}{node.name}.")

    walk(ast.parse(content).body, "")
    rest = b"".join(line for i, line in enumerate(lines) if i not in bodies)
    slots[MODULE] = _sha256(rest)
    return slots


def split_config(content: bytes, format: str) -> dict[str, str]:
    """One digest per key, `config:<section>.<key>`."""
    values: dict[str, object] = {}
    if format == "toml":
        pending: list[tuple[str, object]] = [("", tomllib.loads(content.decode()))]
        while pending:
            key, value = pending.pop()
            if isinstance(value, dict):
                pending.extend(
                    (f"{key}.{k}" if key else k, v) for k, v in value.items()
                )
            else:
                values[key] = value
    else:
        parser = configparser.ConfigParser(interpolation=None)
        parser.read_string(content.decode())
        for section in parser.sections():
            values.update({f"{section}.{k}": v for k, v in parser.items(section)})
    return {
        f"config:{k}": _sha256(json.dumps(v, sort_keys=True, default=str).encode())
        for k, v in values.items()
    }


def _value(slot: str, directory: Path) -> bytes | None:
    """The bytes this machine has for an outside name, or None."""
    kind, _, name = slot.partition(":")
    match kind:
        case "env" if name == "TESTTORRENT_PLATFORM":
            return _platform().encode()
        case "env":
            return os.environb.get(name.encode())
        case "package" if name == "cpython":
            return sys.version.encode()
        case "package":
            try:
                return importlib.metadata.version(name).encode()
            except importlib.metadata.PackageNotFoundError:
                return None
        case "file":
            path = directory / name
            return path.read_bytes() if path.is_file() else None
        case "listing":
            path = directory / name
            if not path.is_dir():
                return None
            names = [e.name + "/" if e.is_dir() else e.name for e in path.iterdir()]
            names.sort(key=lambda n: n.encode("utf-16-be", "surrogatepass"))
            return json.dumps(names, ensure_ascii=False, separators=(",", ":")).encode()
        case _:
            raise ValueError(f"unknown outside name: {slot}")


def _platform() -> str:
    zone = Path("/etc/localtime")
    return " ".join(
        (
            platform.system(),
            platform.machine(),
            *platform.libc_ver(),
            _sha256(zone.read_bytes()) if zone.is_file() else "",
        )
    )


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
