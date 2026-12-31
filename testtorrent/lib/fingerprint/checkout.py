"""The checkout as graph nodes, and a read slot as the input node it names.

A slot is ``file:``, ``code:`` (a module without its function bodies),
``def:path#name``, ``key:path#name``, ``dir:`` or ``env:``.
"""

import ast
import json
import os
import subprocess
import tomllib
from functools import cached_property
from hashlib import sha256
from importlib import metadata
from pathlib import Path

from testtorrent.lib.graph import Node, group

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# Set by pytest and pytest-xdist for their own processes, never by the job.
RUNNER = ("PYTEST_CURRENT_TEST", "PYTEST_XDIST_", "TESTTORRENT_")


def input_node(slot: str, data: bytes | None) -> Node:
    value = {"slot": slot, "type": slot.partition(":")[0], "presence": "absent"}
    if data is not None:
        value |= {"presence": "present", "digest": sha256(data).hexdigest()}
    return Node.of("input", value)


def definitions(source: bytes):
    """A module's skeleton, and the body of each function and method in it."""
    tree = ast.parse(source)
    found = {}

    def strip(body, prefix):
        for node in body:
            if isinstance(node, FUNCTIONS):
                name = prefix + node.name
                found[name] = found.get(name, "") + ast.dump(node)
                node.body = []
            elif isinstance(node, ast.ClassDef):
                strip(node.body, f"{prefix}{node.name}.")

    strip(tree.body, "")
    return ast.dump(tree), found


def config_keys(path: str, data: bytes) -> dict:
    loads = {".json": json.loads, ".toml": lambda b: tomllib.loads(b.decode())}
    try:
        value = loads[path[path.rfind(".") :]](data)
    except (KeyError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


class Checkout:
    def __init__(self, root: Path, environment: dict[str, str]):
        self.root = Path(root).resolve()
        self.files: dict[str, dict[str, Node]] = {}
        # As the run opened it: what a test sets later is not an input.
        self.environment = {
            name: value
            for name, value in environment.items()
            if not name.startswith(RUNNER)
        }

    def names(self) -> list[str]:
        listed = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=self.root,
            capture_output=True,
        )
        if listed.returncode == 0:
            return [os.fsdecode(n) for n in listed.stdout.split(b"\0") if n]
        return [
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
            if path.is_file()
        ]

    def parts(self, name: str) -> dict[str, Node]:
        """Every input one file supplies, by slot."""
        if name not in self.files:
            try:
                data = (self.root / name).read_bytes()
            except OSError:
                data = None
            found = {f"file:{name}": input_node(f"file:{name}", data)}
            if data is not None and name.endswith(".py"):
                try:
                    skeleton, bodies = definitions(data)
                except (SyntaxError, ValueError):
                    skeleton, bodies = None, {}
                    found[f"code:{name}"] = input_node(f"code:{name}", data)
                if skeleton is not None:
                    found[f"code:{name}"] = input_node(
                        f"code:{name}", skeleton.encode()
                    )
                for function, body in bodies.items():
                    slot = f"def:{name}#{function}"
                    found[slot] = input_node(slot, body.encode())
            for key, value in config_keys(name, data or b"").items():
                slot = f"key:{name}#{key}"
                found[slot] = input_node(slot, json.dumps(value, default=str).encode())
            self.files[name] = found
        return self.files[name]

    @cached_property
    def packages(self) -> Node:
        installed = sorted(
            f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions()
        )
        return input_node("env:installed-packages", "\n".join(installed).encode())

    @cached_property
    def variables(self) -> Node:
        """What witnesses that a variable is not set."""
        return input_node("env:", "\0".join(sorted(self.environment)).encode())

    @cached_property
    def folders(self) -> dict[str, dict[str, str | None]]:
        """Each folder's entries by role; a file's entry is its name."""
        found: dict[str, dict[str, str | None]] = {"": {}}
        for name in self.names():
            path = ""
            *parents, leaf = name.split("/")
            for parent in parents:
                found[path][f"d:{parent}"] = None
                path = f"{path}{parent}/"
                found.setdefault(path, {})
            found[path][f"f:{leaf}"] = name
        return found

    def listing(self, folder: str) -> Node:
        entries = "\0".join(sorted(self.folders[folder]))
        return input_node(f"dir:{folder}", entries.encode())

    def input(self, into: dict[str, Node]) -> Node:
        """The root of everything a question about this checkout may name."""

        def build(path: str) -> str:
            members = {}
            for role, name in self.folders[path].items():
                if name is None:
                    members[role] = build(f"{path}{role[2:]}/")
                    continue
                parts = self.parts(name)
                into.update({node.id: node for node in parts.values()})
                slots = {slot: node.id for slot, node in parts.items()}
                members[role] = group("file", slots, into).id
            listing = self.listing(path)
            into[listing.id] = listing
            members["listing"] = listing.id
            return group("directory", members, into).id

        root = build("")
        env = {
            f"env:{k}": input_node(f"env:{k}", v.encode())
            for k, v in self.environment.items()
        }
        env |= {"env:": self.variables, self.packages.value["slot"]: self.packages}
        into.update({node.id: node for node in env.values()})
        slots = {slot: node.id for slot, node in env.items()}
        members = {"tree": root, "env": group("env", slots, into).id}
        return group("input", members, into)

    def read(self, slot: str) -> tuple[Node, Node | None]:
        """The input node a slot names now, and the witness of an absent one."""
        kind, _, rest = slot.partition(":")
        if kind == "env":
            value = self.environment.get(rest)
            if value is None:
                return input_node(slot, None), self.variables
            return input_node(slot, value.encode()), None
        if kind == "dir":
            path = rest if rest == "" or rest.endswith("/") else f"{rest}/"
            found = self.listing(path) if path in self.folders else None
            return found or input_node(slot, None), None
        name = rest.partition("#")[0]
        node = self.parts(name).get(slot) or input_node(slot, None)
        if node.value["presence"] == "present":
            return node, None
        whole = self.files[name][f"file:{name}"]
        if whole.value["presence"] == "present":
            return node, whole
        folder = name.rpartition("/")[0]
        while folder and f"{folder}/" not in self.folders:
            folder = folder.rpartition("/")[0]
        return node, self.listing(f"{folder}/" if folder else "")
