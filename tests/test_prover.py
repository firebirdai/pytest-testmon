"""`python -m testtorrent.prover` driven through a pipe on a two-file project."""

import base64
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

_PROJECT = {
    "conftest.py": "",
    "app.py": "def add(a, b):\n    return a + b\n",
    "test_sum.py": """\
import os
import subprocess

import pytest

import app


def test_sum():
    assert app.add(1, 2) == 3


def test_env():
    assert os.environ.get("GREETING") != "no"


def test_child():
    subprocess.run(["true"], check=True)


@pytest.mark.skip
def test_skipped():
    pass


def test_wrong():
    assert app.add(1, 1) == 3
""",
    "test_other.py": "def test_other():\n    print('noise on stdout')\n",
}

Send = Callable[..., dict[str, Any]]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name, text in _PROJECT.items():
        (tmp_path / name).write_text(text)
    return tmp_path


@pytest.fixture
def start(root: Path) -> Iterator[Callable[..., Send]]:
    started: list[subprocess.Popen[str]] = []

    def run(*options: str) -> Send:
        process = subprocess.Popen(
            [sys.executable, "-m", "testtorrent.prover", *options],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "GREETING": "hi"},
        )
        started.append(process)

        def send(type: str, **fields: Any) -> dict[str, Any]:
            assert process.stdin and process.stdout
            process.stdin.write(json.dumps({"type": type, **fields}) + "\n")
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        ready = send("hello", protocol=1, root=str(root))
        assert ready["sharing"] is True, ready
        return send

    yield run
    for process in started:
        assert process.stdin
        process.stdin.write('{"type": "bye"}\n')
        process.stdin.close()
        assert process.wait(timeout=30) == 0


def _test(send: Send, name: str, file: str = "test_sum.py") -> dict[str, Any]:
    parameters = {"file": file, "name": name}
    question = {"piece": file, "rule": "pytest.call", "parameters": parameters}
    return send("ask", id=name, question=question)


def _names(reply: dict[str, Any]) -> set[str]:
    return {e.get("path") or e.get("name") or e["slot"] for e in reply["consumed"]}


def test_goals_and_discovery_list_the_files_and_their_tests(start: Callable[..., Send]) -> None:
    send = start()
    goals = send("goals")["questions"]
    assert [q["piece"] for q in goals] == ["test_other.py", "test_sum.py"]
    found = send("ask", id="d", question=goals[1])
    assert found["outcome"] == "pass"
    names = [q["parameters"]["name"] for q in found["questions"]]
    assert names == ["test_sum", "test_env", "test_child", "test_skipped", "test_wrong"]
    assert {"conftest.py", "test_sum.py", "app.py"} <= {s.split(":")[1] if ":" in s else s for s in _names(found)}


def test_a_passing_test_names_what_it_consumed(start: Callable[..., Send]) -> None:
    send = start()
    reply = _test(send, "test_sum")
    assert reply["outcome"] == "pass", reply
    names = _names(reply)
    assert "conftest.py" in names
    assert any("app.py" in name for name in names), names
    assert "pytest" in names


def test_an_environment_value_is_named_and_bound(start: Callable[..., Send]) -> None:
    send = start()
    assert {"kind": "env", "name": "GREETING"} in _test(send, "test_env")["consumed"]
    bound = send("bind", id="b", slot="env:GREETING")
    assert base64.b64decode(bound["value"]) == b"hi"
    assert send("bind", id="b", slot="env:UNSET_HERE")["value"] is None


def test_a_subprocess_is_not_shared(start: Callable[..., Send]) -> None:
    reply = _test(start(), "test_child")
    assert reply["not_shared"] == "subprocess environment"
    assert "consumed" not in reply


def test_a_test_that_did_not_run_is_never_passed(start: Callable[..., Send]) -> None:
    send = start()
    assert _test(send, "test_skipped")["outcome"] == "not_run"
    assert _test(send, "test_absent")["outcome"] != "pass"
    assert _test(send, "test_wrong")["outcome"] == "fail"


@pytest.mark.parametrize("options", [["-k", "sum"], ["--setup-only"], ["-p", "no:warnings"]])
def test_an_answer_under_command_line_options_is_not_shared(
    start: Callable[..., Send], options: list[str]
) -> None:
    send = start(*options)
    reply = _test(send, "test_sum")
    assert reply["not_shared"] == "command-line options"
    assert "consumed" not in reply
    if options[0] == "--setup-only":
        assert reply["outcome"] == "not_run"


def test_split_names_each_function_and_the_module(start: Callable[..., Send]) -> None:
    parts = start()("split", id="s", path="app.py", rule="split.python", parameters={})
    assert [p["role"] for p in parts["parts"]] == ["python-function:<module>", "python-function:add"]
