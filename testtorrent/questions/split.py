"""Split: the names inside a file's content, each with its own digest.

From graph.md, "Questions":

> | **Split** | a file's content | each name inside it and that name's own digest: functions, methods, classes, the module body, the declarations; for a `.toml`, `.ini` or `.cfg` file, each key | nothing; it is a pure function of content |

From graph.md, "Names and content":

> A name owns its own text, so adding a test to a file changes the file's declarations and its discovery, and no other test in it.
"""

import ast
import configparser
import copy
import inspect
import json
import tomllib
from collections.abc import Mapping
from hashlib import sha256
from typing import Literal

from testtorrent.nodes.models import GraphNode, GraphObject
from testtorrent.nodes.name import group, input_node, named
from testtorrent.observe.scope import Answered, Scope, Value, answer

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def question(content_digest: str, format: Literal["toml", "ini"] | None) -> GraphObject:
    """Build the split question of a content: of a Python file, or of a configuration file."""
    value = {
        "rule": "split.python" if format is None else "split.config",
        "ruleVersion": "1",
        "phase": "intermediate",
        "parameters": {} if format is None else {"format": format},
        "outputs": {"names": "name-group"},
    }
    edges = [{"role": "content", "target": _content(content_digest).id}]
    return named(GraphNode.from_dict({"kind": "question", "value": value, "edges": edges}))


def python(content: bytes) -> Answered:
    """Split a Python file into its functions, module body and declarations."""
    names = {f"python-function:{name}": digest for name, digest in names_of(content).items()}
    return _split(content, None, names)


def config(content: bytes, format: Literal["toml", "ini"]) -> Answered:
    """Split a configuration file into its keys."""
    keys = _toml_keys(content) if format == "toml" else _ini_keys(content)
    return _split(content, format, {f"config:{key}": digest for key, digest in keys.items()})


def names_of(content: bytes) -> Mapping[str, str]:
    """Give each name inside a Python file the digest of its own text."""
    tree = ast.parse(content)
    _unindent_docstrings(tree)
    texts: dict[str, list[str]] = {}
    declarations: list[str] = []
    _define(tree, "", texts, declarations)
    texts["<module>"] = [_dump(_Undefined().visit(copy.deepcopy(tree)))]
    texts["<declarations>"] = declarations
    return {name: sha256("\n".join(parts).encode("utf-8", "surrogatepass")).hexdigest() for name, parts in texts.items()}


class _Undefined(ast.NodeTransformer):
    """Take every function and class definition out of top-level code."""

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Leave a function's body out."""
        return None

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """Leave a coroutine's body out."""
        return None

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """Leave a class's body out."""
        return None


def _dump(node: ast.AST) -> str:
    """Write a tree without lines or columns, so that reformatting changes nothing."""
    return ast.dump(node, include_attributes=False)


def _define(node: ast.AST, under: str, texts: dict[str, list[str]], declarations: list[str]) -> None:
    """Take the text of every function and class that top-level code and class bodies define."""
    for child in ast.iter_child_nodes(node):
        if not isinstance(child, _DEFINITIONS):
            _define(child, under, texts, declarations)
            continue
        name = f"{under}{child.name}"
        if isinstance(child, ast.ClassDef):
            own = copy.deepcopy(child)
            _Undefined().generic_visit(own)
            texts.setdefault(name, []).append(_dump(own))
            declarations.append(" ".join(["class", name, *map(_dump, [*child.bases, *child.keywords, *child.decorator_list])]))
            _define(child, f"{name}.", texts, declarations)
        else:
            texts.setdefault(name, []).append(_dump(child))
            returns = [child.returns] if child.returns else []
            declared = [child.args, *child.decorator_list, *returns]
            declarations.append(" ".join([type(child).__name__, name, *map(_dump, declared)]))


def _unindent_docstrings(tree: ast.Module) -> None:
    """Forget how a docstring is indented, which a formatter changes."""
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, *_DEFINITIONS)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                if isinstance(first.value.value, str):
                    first.value.value = inspect.cleandoc(first.value.value)


def _content(digest: str) -> GraphObject:
    """Build the input a split question is handed."""
    value = {"slot": "content", "type": "file", "presence": "present", "digest": digest}
    return named(GraphNode.from_dict({"kind": "input", "value": value, "edges": []}))


def _split(content: bytes, format: Literal["toml", "ini"] | None, names: Mapping[str, str]) -> Answered:
    """Answer a split question with the group of its names."""
    inputs = {slot: input_node(slot, digest) for slot, digest in names.items()}
    made = group("names", {slot: node.id for slot, node in inputs.items()})
    digest = sha256(content).hexdigest()
    nodes = (*made, *inputs.values(), _content(digest))
    return answer(question(digest, format), Scope(), Value("names", "name-group", made[0].id, nodes))


def key_name(parts: tuple[str, ...]) -> str:
    """Join the parts of a TOML key, quoting a part that itself holds a dot."""
    return ".".join(json.dumps(part) if "." in part else part for part in parts)


def _value_digest(value: object) -> str:
    """Hash one configuration value, telling its type."""
    text = json.dumps(value, sort_keys=True, default=repr, ensure_ascii=False)
    return sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def _toml_keys(content: bytes) -> dict[str, str]:
    """Name every key of a TOML file, the tables among them."""
    keys: dict[str, str] = {}

    def walk(table: Mapping[str, object], under: tuple[str, ...]) -> None:
        """Give every key below a table its digest."""
        for key, value in table.items():
            keys[key_name((*under, key))] = _value_digest(value)
            if isinstance(value, dict):
                walk(value, (*under, key))

    walk(tomllib.loads(content.decode()), ())
    return keys


def _ini_keys(content: bytes) -> dict[str, str]:
    """Name every section of an ini file and every `section.option` in it."""
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.read_string(content.decode())
    keys: dict[str, str] = {}
    for section in (parser.default_section, *parser.sections()):
        options = dict(parser.items(section))
        keys[section] = _value_digest(options)
        keys.update({f"{section}.{option}": _value_digest(value) for option, value in options.items()})
    return keys
