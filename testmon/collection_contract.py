"""Compare independently collected pytest items across worker environments."""

from hashlib import sha256
import inspect
import json
import os
from pathlib import Path

import pytest

EXECUTION_MARKERS = {"skip", "skipif", "xfail", "usefixtures", "filterwarnings"}


def fixture_identity(definition, root: Path) -> tuple[str, str, str, int | None]:
    function = inspect.unwrap(definition.func)
    code = getattr(function, "__code__", None)
    location = function.__module__
    if code is not None:
        path = Path(code.co_filename).resolve()
        if path.is_relative_to(root):
            location = path.relative_to(root).as_posix()
    return (
        definition.scope,
        location,
        function.__qualname__,
        (code.co_firstlineno if code is not None else None),
    )


def encode_marker_argument(value):
    if isinstance(value, type):
        return {"type": [value.__module__, value.__qualname__]}
    raise TypeError(f"Unsupported execution marker argument: {type(value).__name__}")


def collect_contract(session: pytest.Session) -> dict[str, str]:
    contracts = {}
    for item in session.items:
        fixture_info = getattr(item, "_fixtureinfo", None)
        fixtures = (
            {
                name: [
                    fixture_identity(definition, session.config.rootpath)
                    for definition in fixture_info.name2fixturedefs.get(name, ())
                ]
                for name in item.fixturenames
            }
            if fixture_info is not None
            else {}
        )
        markers = [
            (mark.name, mark.args, mark.kwargs)
            for mark in item.iter_markers()
            if mark.name in EXECUTION_MARKERS
        ]
        try:
            data = json.dumps(
                (fixtures, markers), sort_keys=True, default=encode_marker_argument
            )
        except TypeError as error:
            raise pytest.UsageError(
                f"Cannot compare the collection contract for {item.nodeid}: {error}"
            ) from error
        contracts[item.nodeid] = sha256(data.encode()).hexdigest()
    if len(contracts) != len(session.items):
        raise pytest.UsageError("Duplicate pytest node IDs in the collection contract")
    return contracts


def write_contract(path: Path, session: pytest.Session) -> None:
    contract = collect_contract(session)
    path.write_text(
        json.dumps({"checkout": os.environ.get("GITHUB_SHA"), "cases": contract}),
        encoding="utf-8",
    )


def read_contract(path: Path) -> dict[str, str]:
    try:
        contract = json.loads(path.read_bytes())
        cases = contract["cases"]
        if contract["checkout"] != os.environ.get("GITHUB_SHA"):
            raise ValueError("checkout differs")
        if not isinstance(cases, dict) or any(
            not isinstance(digest, str) or len(digest) != 64
            for digest in cases.values()
        ):
            raise ValueError("invalid case digests")
    except (KeyError, ValueError, TypeError, OSError) as error:
        raise pytest.UsageError(
            f"Invalid Testmon collection contract: {error}"
        ) from error
    return cases
