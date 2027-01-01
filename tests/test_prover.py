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


def _test(send: Send, file: str = "test_sum.py") -> dict[str, Any]:
    question = {"piece": file, "rule": "pytest.file", "parameters": {"file": file}}
    return send("ask", id="q", question=question)


def _names(reply: dict[str, Any]) -> set[str]:
    return {e.get("path") or e.get("name") for e in reply["consumed"]}


def test_goals_are_the_test_files(start: Callable[..., Send]) -> None:
    goals = start()("goals")["questions"]
    assert [q["ref"] for q in goals] == ["test_other.py", "test_sum.py"]


def test_one_answer_for_the_file_carries_each_test(root: Path, start: Callable[..., Send]) -> None:
    reply = _test(start())
    outcomes = {t["id"].split("::")[1]: t["outcome"] for t in reply["tests"]}
    assert reply["outcome"] == "fail"
    assert outcomes["test_sum"] == "pass" and outcomes["test_wrong"] == "fail"
    assert outcomes["test_skipped"] == "skip"


def test_a_file_names_what_its_run_consumed(root: Path, start: Callable[..., Send]) -> None:
    (root / "test_env.py").write_text("import os\nimport app\ndef test_env():\n    os.environ.get('COLOUR')\n")
    send = start()
    reply = _test(send, "test_env.py")
    assert reply["outcome"] == "pass"
    assert {"app.py", "test_env.py", "COLOUR"} <= _names(reply)


def test_a_subprocess_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "test_child.py").write_text("import subprocess\ndef test_child():\n    subprocess.run(['true'])\n")
    assert _test(start(), "test_child.py")["not_shared"]


def test_an_answer_under_command_line_options_is_not_shared(
    start: Callable[..., Send],
) -> None:
    assert _test(start("-x"))["not_shared"] == "command-line options"
