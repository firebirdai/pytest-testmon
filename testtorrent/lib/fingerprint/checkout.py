"""The checkout as graph nodes, and a read slot as the input node it names.

A slot is ``file:``, ``code:`` (a module without its function bodies),
``def:path#/name``, ``key:path#/name``, ``dir:folder/.`` or ``env:``. A slot split at ``/``
is the path of edge roles to its node from the input root: that is how the server
looks a name up, and a name that is not there is absent. No slot's path leads on
to another's, and a file's definitions have a level of their own.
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

from testtorrent.lib.graph import Node

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
# Set by pytest and pytest-xdist for their own processes, never by the job.
RUNNER = ("PYTEST_CURRENT_TEST", "PYTEST_XDIST_", "TESTTORRENT_")


def input_node(slot: str, data: bytes | None) -> Node:
    value = {"slot": slot, "type": slot.partition(":")[0], "presence": "absent"}
    if data is not None:
        value |= {"presence": "present", "digest": sha256(data).hexdigest()}
    return Node.of("input", value)


def key_slot(path: str, key: str) -> str:
    """A key may hold a slash, which would otherwise read as a level of the tree."""
    return f"key:{path}#/{key.replace('%', '%25').replace('/', '%2F')}"


def directory(members: dict[str, str], into: dict[str, Node]) -> Node:
    """A level of the input tree. Never paged: the server follows one role a level."""
    value = {"purpose": "input", "count": len(members)}
    node = Node.of("group", value, members.items())
    into[node.id] = node
    return node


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
                    slot = f"def:{name}#/{function}"
                    found[slot] = input_node(slot, body.encode())
            for key, value in config_keys(name, data or b"").items():
                slot = key_slot(name, key)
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
    def folders(self) -> dict[str, list[str]]:
        """Each folder's entries, the folder of the checkout itself being ``.``."""
        found: dict[str, set[str]] = {".": set()}
        for name in self.names():
            path = "."
            *parents, leaf = name.split("/")
            for parent in parents:
                found[path].add(f"{parent}/")
                path = parent if path == "." else f"{path}/{parent}"
                found.setdefault(path, set())
            found[path].add(leaf)
        return {path: sorted(entries) for path, entries in found.items()}

    def listing(self, folder: str) -> Node:
        entries = self.folders.get(folder)
        data = None if entries is None else "\0".join(entries).encode()
        return input_node(f"dir:{folder}/.", data)

    def variable(self, name: str) -> Node:
        value = self.environment.get(name)
        return input_node(f"env:{name}", None if value is None else value.encode())

    def input(self, into: dict[str, Node]) -> Node:
        """The root of everything a question about this checkout may name."""
        nodes = [node for name in self.names() for node in self.parts(name).values()]
        nodes += [self.listing(folder) for folder in self.folders]
        nodes += [self.variable(name) for name in self.environment]
        nodes.append(self.packages)
        tree: dict = {}
        for node in nodes:
            if node.value["presence"] == "absent":
                continue
            into[node.id] = node
            *above, leaf = node.value["slot"].split("/")
            level = tree
            for part in above:
                level = level.setdefault(part, {})
            level[leaf] = node.id

        def build(level: dict) -> Node:
            members = {
                role: entry if isinstance(entry, str) else build(entry).id
                for role, entry in level.items()
            }
            return directory(members, into)

        return build(tree)

    def read(self, slot: str) -> Node:
        """The input node a slot names now, absent if the checkout has none."""
        kind, _, rest = slot.partition(":")
        if kind == "env":
            if slot == self.packages.value["slot"]:
                return self.packages
            return self.variable(rest)
        if kind == "dir":
            return self.listing(rest.removesuffix("/."))
        name = rest.partition("#")[0]
        return self.parts(name).get(slot) or input_node(slot, None)
