"""The prover process: one JSON request per line on stdin, one JSON reply per line on stdout.

usage: python -m testtorrent.prover [PYTEST OPTION ...]
"""

import base64
import json
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, BinaryIO

from testtorrent import split, trace
from testtorrent.observe import Observer

_OMIT = ["__pycache__", ".pytest_cache"]
_OPTIONS = "command-line options"

Reply = dict[str, Any]


class _Reports:
    """A pytest plugin collecting what one run reported."""

    def __init__(self) -> None:
        self.tests: list[Any] = []
        self.failures: list[str] = []
        self.items: list[str] = []

    def pytest_runtest_logreport(self, report: Any) -> None:
        self.tests.append(report)

    def pytest_collectreport(self, report: Any) -> None:
        if report.failed:
            self.failures.append(report.longreprtext)

    def pytest_collection_finish(self, session: Any) -> None:
        self.items = [item.nodeid for item in session.items]


class Prover:
    """Holds the root, the pytest options and why nothing can be shared."""

    def __init__(self, root: Path, options: list[str]) -> None:
        self._root = root.resolve()
        self._options = options
        self._unavailable = trace.unavailable()
        # No kind of consumed entry names an option, so an answer under one is not shared.
        flagged = options or sys.flags.optimize or sys.warnoptions
        self._refusal = self._unavailable or (_OPTIONS if flagged else None)

    def ready(self) -> Reply:
        sharing = self._unavailable or True
        return {"type": "ready", "protocol": 1, "sharing": sharing, "omit": _OMIT}

    def goals(self) -> Reply:
        """A discovery question for each file pytest collects tests from, or fails to."""
        found = self._forked(self._goal_files)
        if "died" in found:
            raise RuntimeError(f"goals: {found['died']}")
        questions = [_question(f, "pytest.discover", "discovery", f, {"file": f}) for f in found["files"]]
        return {"type": "goals", "questions": questions}

    def ask(self, id: str, question: Mapping[str, Any]) -> Reply:
        parameters = question["parameters"]
        answered = self._forked(lambda: self._answer(question["rule"], parameters))
        if "died" in answered:
            reason = answered["died"]
            answered = {"outcome": "fail", "not_shared": reason, "report": reason}
        return {"type": "answer", "id": id, **answered}

    def _pytest(self, target: list[str]) -> tuple[int, _Reports]:
        import pytest  # imported in the forked child, under its watch

        reports = _Reports()
        fixed = ["-q", "-p", "no:cacheprovider", f"--rootdir={self._root}"]
        status = pytest.main([*fixed, *self._options, *target], plugins=[reports])
        return int(status), reports

    def _goal_files(self) -> Reply:
        status, reports = self._pytest(["--collect-only"])
        files = {item.split("::")[0] for item in reports.items}
        if status not in (0, 5) and not files:
            raise RuntimeError("\n".join(reports.failures) or f"pytest exited {status}")
        return {"files": sorted(files)}

    def _answer(self, rule: str, parameters: Mapping[str, str]) -> Reply:
        file = parameters["file"]
        discovery = rule == "pytest.discover"
        target = str(self._root / file)
        if not discovery:
            target += "::" + parameters["name"]
        watching = Observer(self._root).watch()
        status, reports = self._pytest(["--collect-only", target] if discovery else [target])
        consumption = watching.close()
        reply: Reply = {}
        if discovery:
            reply["outcome"] = "pass" if status in (0, 5) else "fail"
            reply["questions"] = [
                _question(i, "pytest.call", "body", file, {"file": file, "name": i.split("::", 1)[1]})
                for i in reports.items
            ]
        else:
            reply["outcome"] = _outcome(status, reports)
        shown = [r.longreprtext for r in reports.tests if r.failed] + reports.failures
        if reply["outcome"] == "fail":
            report = "\n".join(shown) or f"pytest exited {status}"
            reply["report"] = report.encode()[:65536].decode(errors="ignore")
        refusal = self._refusal or consumption.not_shared
        if refusal:
            reply["not_shared"] = " ".join(refusal.split())
        elif reply["outcome"] != "not_run":
            reply["consumed"] = list(consumption.consumed)
        return reply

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


def _outcome(status: int, reports: _Reports) -> str:
    """`pass` only for a test whose call ran and passed, with clean set-up and clean-up."""
    if any(r.failed for r in reports.tests) or reports.failures:
        return "fail"
    if not any(r.when == "call" and r.passed for r in reports.tests):
        return "not_run"
    return "pass" if status == 0 else "fail"


def _question(ref: str, rule: str, phase: str, piece: str, parameters: dict[str, str]) -> Reply:
    return {
        "ref": ref,
        "piece": piece,
        "rule": rule,
        "ruleVersion": "1",
        "phase": phase,
        "parameters": parameters,
        "outputs": {},
    }


def serve(requests: BinaryIO, out: BinaryIO, options: list[str]) -> None:
    prover: Prover | None = None
    root = Path()
    for line in requests:
        request = json.loads(line)
        kind = request["type"]
        if kind == "bye":
            return
        if kind == "hello":
            root = Path(request["root"])
            prover = Prover(root, options)
            reply = prover.ready()
        elif prover is None:
            raise ValueError("no hello")
        elif kind == "goals":
            reply = prover.goals()
        elif kind == "ask":
            reply = prover.ask(request["id"], request["question"])
        elif kind == "split":
            data = (root / request["path"]).read_bytes()
            if request["rule"] == "split.python":
                slots = split.split_python(data)
            else:
                slots = split.split_config(data, str(request["parameters"]["format"]))
            parts = [{"role": r, "digest": d} for r, d in sorted(slots.items())]
            reply = {"type": "parts", "id": request["id"], "parts": parts}
        elif kind == "bind":
            held = split.value(request["slot"])
            encoded = None if held is None else base64.b64encode(held).decode()
            reply = {"type": "bound", "id": request["id"], "value": encoded}
        elif kind == "piece_done":
            reply = {"type": "done"}
        else:
            raise ValueError(f"unknown request: {kind}")
        out.write(json.dumps(reply).encode() + b"\n")
        out.flush()


def main() -> None:
    # The protocol keeps the real stdin and stdout; pytest and tests get neither.
    requests = os.fdopen(os.dup(0), "rb")
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)
    os.dup2(2, 1)
    serve(requests, out, sys.argv[1:])


if __name__ == "__main__":
    main()
