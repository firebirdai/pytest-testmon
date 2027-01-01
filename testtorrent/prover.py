"""The prover process: one JSON request per line on stdin, one JSON reply per line on stdout.

usage: python -m testtorrent.prover [--environment VALUE] [PYTEST OPTION ...]
"""

import base64
import json
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from glob import glob
from pathlib import Path
from typing import Any, BinaryIO

from testtorrent import binds, trace
from testtorrent.observe import CONFIGURATION, Observer

_OMIT = ["__pycache__", ".pytest_cache", ".git"]
_NO_ENVIRONMENT = f"no environment value: give --environment or {binds.ENVIRONMENT}"

Reply = dict[str, Any]


def _warm() -> None:
    """Load the prover's own tools once: every question's process starts with them, and their versions are
    in every answer. Nothing of the project is imported."""
    from testtorrent import blocks, run  # noqa: F401 (imported for the children)


class Prover:
    """Holds the root, the pytest options, the environment's value and why nothing can be shared."""

    def __init__(self, root: Path, options: list[str]) -> None:
        self._root = root.resolve()
        self._options = list(options)
        supplied = os.environ.get(binds.ENVIRONMENT, "")
        if self._options[:1] == ["--environment"]:
            supplied, self._options = "".join(self._options[1:2]), self._options[2:]
        self._environment = binds.environment(supplied, self._options)
        self._refusal = trace.unavailable() or (None if supplied else _NO_ENVIRONMENT)
        _warm()

    def ready(self) -> Reply:
        sharing = self._refusal or True
        always = list(binds.ALWAYS_BOUND)
        return {"type": "ready", "protocol": binds.PROTOCOL, "sharing": sharing, "omit": _OMIT, "always": always}

    def bind(self, slot: str) -> bytes | None:
        return binds.value(slot, self._environment)

    def goals(self) -> Reply:
        """The files pytest's own rules take tests from; nothing is imported."""
        return {"type": "goals", "files": test_files(self._root)}

    def ask_piece(self, piece: str, asks: list[Mapping[str, str]]) -> Reply:
        """The asked tests of one file, in one run."""
        tests = [a["test"] for a in asks]
        answered = self._forked(lambda: self._answer(piece, tests))
        died = answered.get("died")
        if died:
            lost = {"outcome": "fail", "not_shared": died, "report": died}
            answered = {"tests": {t: lost for t in tests}, "unasked": []}
        else:
            ran = answered["ran"]
            used, refusal = self._consumed(ran, [t for t in tests if answered["tests"][t]["outcome"] != "not_run"])
            for test, consumed in used.items():
                found = {"not_shared": refusal} if refusal else {"consumed": consumed}
                answered["tests"][test].update(found)
        answers = [{"id": a["id"], **answered["tests"][a["test"]]} for a in asks]
        return {"type": "answers", "piece": piece, "answers": answers, "unasked": answered["unasked"]}

    def collect(self, file: str) -> Reply:
        """The tests of a file, and what the list of them depends on or why that is not shared."""
        found = self._forked(lambda: self._watched(file))
        if "died" in found:
            found = {"tests": [], "error": found["died"]}
        ran = found.pop("ran", None)
        if ran:
            used, refusal = self._consumed(ran, [""])
            found.update({"not_shared": refusal} if refusal else {"consumed": used[""]})
        return {"type": "collected", "file": file, **found}

    def _consumed(self, ran: Reply, tests: list[str]) -> tuple[dict[str, list[dict[str, str]]], str | None]:
        """Each test's consumed entries, or why the run is not shared. Here and not in the run's
        process, so that a file is cut once, whatever the number of pieces that executed it."""
        from testtorrent.blocks import executed

        empty: dict[str, list[dict[str, str]]] = {test: [] for test in tests}
        if ran["refusal"]:
            return empty, ran["refusal"]
        lines, shared = ran["lines"], ran["shared"]
        measured = set(shared).union(*(set(files) for files in lines.values()))
        used: dict[str, list[dict[str, str]]] = {}
        whole: set[str] = set()
        # Most files a test names were run only at import: one fingerprint each, whatever the tests.
        at_import = {path: executed(self._root / path, set(run)) for path, run in shared.items()}
        for test in tests:
            files = lines.get(test, {})
            used[test] = []
            for path in sorted({*files, *shared}):
                own = files.get(path)
                sums = executed(self._root / path, {*own, *shared.get(path, ())}) if own else at_import[path]
                if sums is None:
                    whole.add(path)
                else:
                    used[test] += _entries(path, sums)
        # Cut after the run: the files must still be as the run read them.
        if any(_changed(self._root / path, ran["started"]) for path in measured):
            return empty, "a file changed while the question ran"
        # A Python file testmon gives blocks for is held by those, unless something also read it as data.
        traced = [
            e for e in ran["consumed"]
            if not (e["kind"] == "read" and e["path"] in measured - whole - set(ran["data"]))
        ]
        return {test: traced + entries for test, entries in used.items()}, None

    def blocks(self, files: list[str]) -> Reply:
        found = self._forked(lambda: self._blocks(files))
        if "died" in found:
            found = {"files": {file: [{"kind": "read", "path": file}] for file in files}}
        return {"type": "blocks", **found}

    def _pytest(self, file: str, run: Any, *extra: str) -> int:
        from testtorrent.run import STOCK_TESTMON

        off = [part for name in ("cacheprovider", *STOCK_TESTMON) for part in ("-p", f"no:{name}")]
        fixed = ["-q", *off, f"--rootdir={self._root}"]
        import pytest  # imported in the forked child, under its watch

        return int(pytest.main([*fixed, *extra, *self._options, str(self._root / file)], plugins=[run]))

    def _blocks(self, files: list[str]) -> Reply:
        from testtorrent.blocks import checksums

        found: dict[str, list[dict[str, str]]] = {}
        for file in files:
            sums = checksums(self._root / file)
            if sums is None:
                # Only a name that is not there is absent; `exists` answers False for a bad name too.
                there = os.path.exists(self._root / file) or "\0" in file
                kind = "read" if there else "absent"
                found[file] = [{"kind": kind, "path": file}]
            else:
                found[file] = _entries(file, sums)
        return {"files": found}

    def _run(self, file: str, asked: set[str] | None, *extra: str) -> tuple[Any, int, Reply]:
        """One pytest run of a file under the watch: its plugin, its exit and what it ran and read."""
        watching = Observer(self._root).watch()
        from testtorrent.blocks import Tracking  # under the watch, as pytest is
        from testtorrent.run import Run

        tracking = Tracking(self._root)
        run = Run(tracking, asked)
        status = self._pytest(file, run, *extra)
        lines, shared = tracking.finish()
        consumption = watching.close()
        # Whether the run is shared is decided first: a file is cut only for an answer that is.
        refusal = self._refusal or consumption.not_shared
        if not refusal and (tracking.lost or file not in set(shared).union(*lines.values())):
            refusal = "coverage did not measure the whole run"
        if not refusal and status not in (0, 1, 5):
            refusal = f"pytest exited {status}"
        if not refusal and run.failures:
            refusal = "the file did not collect"
        if refusal:
            return run, status, {"refusal": " ".join(refusal.split())}
        return run, status, {
            "refusal": None,
            "lines": {test: {p: sorted(n) for p, n in files.items()} for test, files in lines.items()},
            "shared": {path: sorted(n) for path, n in shared.items()},
            "consumed": consumption.consumed,
            "data": sorted(consumption.data),
            "started": consumption.started,
        }

    def _watched(self, file: str) -> Reply:
        """The tests of a file with what collecting them consumed."""
        run, status, ran = self._run(file, None, "--collect-only")
        if run.failures or status not in (0, 5):
            return {"tests": [], "error": "\n".join(run.failures) or f"pytest exited {status}"}
        return {"tests": run.collected, "ran": ran}

    def _answer(self, file: str, tests: list[str]) -> Reply:
        run, _, ran = self._run(file, set(tests))
        answers = {test: run.outcome(test) for test in tests}
        return {"tests": answers, "unasked": [t for t in run.collected if t not in tests], "ran": ran}

    def _forked(self, work: Callable[[], Reply]) -> Reply:
        """One child does one piece of work and exits, so no question sees another's imports."""
        with tempfile.TemporaryFile() as left:
            child = os.fork()
            if child == 0:
                status = 1
                try:
                    os.chdir(self._root)
                    sys.dont_write_bytecode = True
                    left.write(json.dumps(work()).encode())
                    left.flush()
                    status = 0
                except BaseException as error:  # the parent reports it as died
                    print(f"prover: {error!r}", file=sys.stderr)
                finally:
                    sys.stdout.flush()
                    os._exit(status)
            _, status = os.waitpid(child, 0)
            code = os.waitstatus_to_exitcode(status)
            left.seek(0)
            data = left.read()
        if code or not data:
            return {"died": f"the question's process exited {code} before answering"}
        return json.loads(data)


def test_files(root: Path) -> list[str]:
    """`testpaths` and `python_files` of the root's configuration, applied as pytest does."""
    from _pytest.config.findpaths import load_config_dict_from_file
    from _pytest.pathlib import fnmatch_ex

    settings: dict[str, Any] = {}
    for name in CONFIGURATION:
        if (root / name).is_file():
            found = load_config_dict_from_file(root / name)
            if found is not None:
                settings = {k: getattr(v, "value", v) for k, v in found.items()}
                break

    def listed(key: str, default: str) -> list[str]:
        value = settings.get(key) or default
        return value.split() if isinstance(value, str) else list(value)

    patterns = listed("python_files", "test_*.py *_test.py")
    skipped = listed("norecursedirs", "*.egg .* _darcs build CVS dist node_modules venv {arch}")
    files: set[str] = set()
    tops = [root / p for t in listed("testpaths", ".") for p in sorted(glob(t, root_dir=root))]
    for top in tops:
        for directory, names, entries in os.walk(top):
            names[:] = [n for n in names if not any(fnmatch_ex(p, Path(directory, n)) for p in skipped)]
            for entry in entries:
                path = Path(directory, entry)
                if entry.endswith(".py") and any(fnmatch_ex(p, path) for p in patterns):
                    files.add(path.relative_to(root).as_posix())
    return sorted(files)


def _changed(path: Path, since: int) -> bool:
    try:
        return path.stat().st_ctime_ns >= since
    except OSError:
        return True


def _entries(path: str, checksums: list[int]) -> list[dict[str, str]]:
    return [{"kind": "block", "name": f"{path}#{c}"} for c in sorted(set(checksums))]


def serve(requests: BinaryIO, out: BinaryIO, options: list[str]) -> None:
    prover: Prover | None = None
    for line in requests:
        request = json.loads(line)
        kind = request["type"]
        if kind == "bye":
            return
        try:
            if kind == "hello":
                prover = Prover(Path(request["root"]), options)
                reply = prover.ready()
            elif prover is None:
                raise ValueError("no hello")
            else:
                reply = _reply(prover, kind, request)
        except Exception as error:  # the swarm counts what it asked as errored and goes on
            reply = {"type": "error", "reason": " ".join(repr(error).split())}
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


def _reply(prover: Prover, kind: str, request: Mapping[str, Any]) -> Reply:
    match kind:
        case "goals":
            return prover.goals()
        case "ask_piece":
            return prover.ask_piece(request["piece"], request["asks"])
        case "collect":
            return prover.collect(request["file"])
        case "blocks":
            return prover.blocks(request["files"])
        case "bind":
            held = prover.bind(request["slot"])
            encoded = None if held is None else base64.b64encode(held).decode()
            return {"type": "bound", "id": request["id"], "value": encoded}
        case _:
            raise ValueError(f"unknown request: {kind}")


def main() -> None:
    trace.under_trace()
    # The protocol keeps the real stdin and stdout; pytest and tests get neither.
    requests = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    try:
        serve(requests, out, sys.argv[1:])
    finally:
        trace.forget()


if __name__ == "__main__":
    main()
