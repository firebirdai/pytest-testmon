"""Collecting one test file is a proof like any other, named `path::<collected>`.

Its record is the file's fingerprint and the test ids collected from it.
"""

import json
import os
import time
from fnmatch import fnmatch
from pathlib import Path

from testtorrent.environment import environment
from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.selection_testmon import Selection

from .records import name_of_all_passed
from .store import Store

# A record holds a file's whole union: fewer per request than the contract allows keeps a reply small.
_FILES_PER_REQUEST = 500


def name_of_collection(path: str) -> str:
    """The name under which collecting a test file is proved."""
    return f"{path}::<collected>"


def _candidates(config) -> dict[str, Path]:
    """Test files under the directories given to pytest, by pytest's own ini options.

    A file too many is harmless: without a record of its collection it is collected.
    """
    patterns, pruned = config.getini("python_files"), config.getini("norecursedirs")
    given = [Path(config.invocation_params.dir, a.split("::")[0]) for a in config.args]
    found = {}
    for top in given:
        for directory, folders, files in os.walk(top):  # nothing for a file
            folders[:] = [
                f for f in folders
                if f != "__pycache__" and not any(fnmatch(f, p) for p in pruned)
                and not Path(directory, f, "pyvenv.cfg").exists()
            ]
            for name in files:
                path = Path(directory, name)
                # pytest collects a file named on the command line whatever a plugin says.
                if any(fnmatch(name, p) for p in patterns) and path not in given and path.is_relative_to(config.rootpath):
                    found[path.relative_to(config.rootpath).as_posix()] = path
    return found


def collection_proof(path: str, content: str, ids: list[str]) -> Proof:
    """A file collected whole: its content and the tests pytest found in it."""
    body = json.dumps({"fingerprint": content, "tests": ids})
    return Proof(name_of_collection(path), content, ProofVerdict("passed"), record=body)


class Decision:
    """Which test files need no collecting, decided once, before collection. Nothing is asked per test."""

    def __init__(self, config, store: Store):
        self.config = config
        self.store = store

    def decide(self) -> tuple[frozenset[str], str]:
        """The files to leave out, and the line that reports them."""
        started = time.monotonic()
        root = str(self.config.rootpath)
        selection = Selection(root, environment(root))
        files = _candidates(self.config)
        left = self._proved(selection, files)
        selection.close()
        if self.store.unreachable:
            left = {}
        line = (
            f"collection: files={len(files)} not-collected={len(left)} "
            f"tests-proved-without-collecting={sum(left.values())} "
            f"decide-seconds={time.monotonic() - started:.2f} store={'unreachable' if self.store.unreachable else 'ok'} "
            f"decide-requests={self.store.fetches + self.store.asks}"
        )
        return frozenset(left), line

    def _proved(self, selection: Selection, files: dict[str, Path]) -> dict[str, int]:
        """The number of tests of each file proved both as collected and as all passed today."""
        paths = sorted(files)
        today = {p: f for p in paths if (f := selection.collected(files[p])) is not None}
        collected: dict[str, set[str]] = {}
        passed: dict[str, list[tuple[set[str], str]]] = {}  # per file: (tests, today's fingerprint)
        for start in range(0, len(paths), _FILES_PER_REQUEST):
            part = paths[start : start + _FILES_PER_REQUEST]
            names = [name_of_collection(p) for p in part] + [name_of_all_passed(p) for p in part]
            reply = self.store.records(names, [])
            for number, bodies in enumerate(reply.records if reply else []):
                path = part[number % len(part)]
                for body in bodies:
                    try:
                        record = json.loads(body)
                        if number < len(part):
                            if record["fingerprint"] == today.get(path):
                                collected.setdefault(path, set()).update(record["tests"])
                        elif path in today and (fingerprint := selection.whole(record["deps"], today[path])):
                            passed.setdefault(path, []).append((set(record["tests"]), fingerprint))
                    except (ValueError, KeyError, TypeError, AttributeError):
                        continue  # unreadable: the file is collected
        asked = {
            path: [f for tests, f in passed.get(path, []) if ids <= tests] for path, ids in collected.items() if ids
        }
        answers = self.store.ask(
            [(name_of_collection(p), today[p]) for p, found in asked.items() if found]
            + [(name_of_all_passed(p), f) for p, found in asked.items() for f in found]
        )
        left = {}
        for path, found in asked.items():
            given = [answers.get((name_of_all_passed(path), f)) for f in found]
            if (
                "passed" in given
                and "failed" not in given
                and answers.get((name_of_collection(path), today[path])) == "passed"
            ):
                left[path] = len(collected[path])
        return left
