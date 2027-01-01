"""`python -m testtorrent.prover` driven through a pipe on a two-file project."""

import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import threading
import time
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


def _gathered(kind: str, readline: Callable[[], str]) -> dict[str, Any]:
    """One streamed reply as one value: every set put back into what names it; `lines` keeps the stream."""
    lines: list[dict[str, Any]] = []
    sets: dict[str, list[dict[str, str]]] = {}
    while True:
        text = readline()
        assert len(text.encode()) < 1 << 20, len(text)
        line = json.loads(text)
        lines.append(line)
        if line["type"] in ("ready", "bound", "error", "end"):
            break
        if line["type"] == "set":
            assert line["id"] not in sets
            # Children come first: a label not yet defined fails here.
            sets[line["id"]] = line["consumed"] + [e for label in line.get("sets", []) for e in sets[label]]

    def whole(line: dict[str, Any]) -> dict[str, Any]:
        found = {k: v for k, v in line.items() if k not in ("type", "sets")}
        if "sets" in line:
            found["consumed"] = [e for label in line["sets"] for e in sets[label]] + line["consumed"]
        return found

    wrote = [path for line in lines if line["type"] == "wrote" for path in line["paths"]]
    match kind, lines[-1]["type"]:
        case "goals", "end":
            reply: dict[str, Any] = {"files": [line["file"] for line in lines[:-1]]}
        case "collect", "end":
            files: dict[str, Any] = {}
            tests: list[str] = []
            for line in lines[:-1]:
                if line["type"] == "test":
                    tests.append(line["name"])
                elif line["type"] == "collected":
                    files[line["file"]] = {"tests": tests, **whole(line)}
                    tests = []
            reply = {"files": files}
        case "ask_piece", "end":
            reply = {"answers": [whole(line) for line in lines if line["type"] == "answer"]}
        case "blocks", "end":
            reply = {"files": {line["file"]: line["entries"] for line in lines[:-1]}}
        case _:
            reply = lines[-1]
    return {**reply, "lines": lines, "wrote": wrote}


@pytest.fixture
def start(root: Path) -> Iterator[Callable[..., Send]]:
    started: list[subprocess.Popen[str]] = []

    def run(*options: str, path: str = "", environment: str = "image-1", python: str = sys.executable) -> Send:
        process = subprocess.Popen(
            [python, "-m", "testtorrent.prover", *options],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "GREETING": "hi", "TESTTORRENT_ENVIRONMENT": environment, "PYTHONPATH": f"{path}:{os.environ['PYTHONPATH']}".strip(":")},
        )
        started.append(process)

        def send(type: str, **fields: Any) -> dict[str, Any]:
            assert process.stdin and process.stdout
            one = fields.pop("file", None)
            if one:
                process.stdin.write(json.dumps({"type": type, "files": [one]}) + "\n")
            else:
                process.stdin.write(json.dumps({"type": type, **fields}) + "\n")
            process.stdin.flush()
            reply = _gathered(type, process.stdout.readline)
            return {**reply["files"][one], "lines": reply["lines"], "wrote": reply["wrote"]} if one else reply

        ready = send("hello", protocol=1, root=str(root))
        assert ready["sharing"] is True or not environment, ready
        send.ready = ready
        return send

    yield run
    for process in started:
        assert process.stdin
        process.stdin.write('{"type": "bye"}\n')
        process.stdin.close()
        assert process.wait(timeout=30) == 0


def _piece(send: Send, file: str = "test_sum.py", *names: str) -> dict[str, dict[str, Any]]:
    """Ask these tests of one file, or all of them; each answer by its test's name."""
    ids = send("collect", file=file)["tests"]
    asks = [{"id": i, "test": i} for i in ids if not names or i.split("::")[1] in names]
    reply = send("ask_piece", piece=file, asks=asks)
    return {a["id"].split("::")[1]: a for a in reply["answers"]}


def _names(answer: dict[str, Any]) -> set[str]:
    return {e.get("path") or e.get("name") for e in answer["consumed"]}


def _blocks(answer: dict[str, Any], path: str) -> set[str]:
    return {e["name"] for e in answer["consumed"] if e["kind"] == "block" and e["name"].startswith(f"{path}#")}


def test_ready_names_the_values_every_answer_consumes(root: Path, start: Callable[..., Send]) -> None:
    send = start()
    always = send("hello", protocol=1, root=str(root))["always"]
    assert "env:TESTTORRENT_ENVIRONMENT" in always
    answer = _piece(send, "test_other.py")["test_other"]
    assert set(always) <= {f"{e['kind']}:{e.get('name')}" for e in answer["consumed"]}


def test_goals_are_the_test_files(start: Callable[..., Send]) -> None:
    assert start()("goals")["files"] == ["test_other.py", "test_sum.py"]


def test_each_test_of_a_piece_has_its_own_outcome(start: Callable[..., Send]) -> None:
    answers = _piece(start())
    outcomes = {name: a["outcome"] for name, a in answers.items()}
    assert outcomes["test_sum"] == "pass" and outcomes["test_wrong"] == "fail"
    assert outcomes["test_skipped"] == "skipped"


def test_a_skipped_test_names_what_it_consumed(start: Callable[..., Send]) -> None:
    assert _names(_piece(start(), "test_sum.py", "test_skipped")["test_skipped"])


def test_only_the_asked_tests_run(start: Callable[..., Send]) -> None:
    send = start()
    reply = send("ask_piece", piece="test_sum.py", asks=[{"id": "a", "test": "test_sum.py::test_sum"}])
    assert [a["id"] for a in reply["answers"]] == ["a"]


def test_a_test_that_is_not_there_is_not_run(start: Callable[..., Send]) -> None:
    reply = start()("ask_piece", piece="test_sum.py", asks=[{"id": "a", "test": "test_sum.py::test_gone"}])
    assert reply["answers"] == [{"id": "a", "outcome": "not_run"}]


_LIB = """\
LIMIT = 10


def first():
    # one
    return 1


def second():
    return 2
"""
_USES = """\
import pytest

import lib


@pytest.fixture(scope="module")
def shared():
    return lib.LIMIT


def test_a(shared):
    assert lib.first() == 1


def test_b(shared):
    assert lib.second() == 2


@pytest.mark.parametrize("n", [1, 2])
def test_n(n):
    assert n
"""


def _lib(root: Path, send: Send) -> dict[str, set[str]]:
    (root / "lib.py").write_text(_LIB)
    (root / "test_lib.py").write_text(_USES)
    answers = _piece(send, "test_lib.py")
    assert {a["outcome"] for a in answers.values()} == {"pass"}
    held = [e for a in answers.values() for e in a["consumed"] if e.get("path") == "lib.py"]
    assert not held, held
    return {name: _blocks(a, "lib.py") for name, a in answers.items()}


def _gone(root: Path, send: Send, held: dict[str, set[str]], old: str, new: str) -> set[str]:
    """The tests that lost a block to this edit of the library."""
    (root / "lib.py").write_text(_LIB.replace(old, new))
    now = {e["name"] for e in send("blocks", files=["lib.py"])["files"]["lib.py"]}
    return {name for name, blocks in held.items() if blocks - now}


def test_a_body_edit_reaches_only_the_test_that_ran_it(root: Path, start: Callable[..., Send]) -> None:
    send = start()
    held = _lib(root, send)
    assert held["test_a"] != held["test_b"]
    assert {"test_n[1]", "test_n[2]"} <= set(held)
    assert _gone(root, send, held, "return 1", "return 3") == {"test_a"}


def test_a_module_line_edit_reaches_every_test_of_the_importing_file(
    root: Path, start: Callable[..., Send]
) -> None:
    send = start()
    held = _lib(root, send)
    assert _gone(root, send, held, "LIMIT = 10", "LIMIT = 11") == set(held)


def test_a_comment_or_a_new_function(root: Path, start: Callable[..., Send]) -> None:
    send = start()
    held = _lib(root, send)
    # testmon's checksum is of the syntax tree: a comment is not in it.
    assert _gone(root, send, held, "# one", "# changed") == set()
    # A new function adds its `def` to the module block, as in testmon.
    added = _gone(root, send, held, "def second", "def third():\n    return 3\n\n\ndef second")
    assert added == set(held)


def test_a_file_that_does_not_parse_is_held_whole(root: Path, start: Callable[..., Send]) -> None:
    (root / "bad.py").write_text("def (:\n")
    files = start()("blocks", files=["bad.py", "gone.py"])["files"]
    assert files == {"bad.py": [{"kind": "read", "path": "bad.py"}], "gone.py": []}


def test_a_failing_test_names_what_it_consumed(start: Callable[..., Send]) -> None:
    assert _blocks(_piece(start(), "test_sum.py", "test_wrong")["test_wrong"], "app.py")


def test_an_existence_check_consumes_presence_not_content(root: Path, start: Callable[..., Send]) -> None:
    (root / "data").mkdir()
    (root / "data/file.txt").write_text("unread")
    (root / "test_there.py").write_text("import os\ndef test_there():\n    assert os.path.exists('data/file.txt')\n")
    answer = _piece(start(), "test_there.py")["test_there"]
    assert answer["outcome"] == "pass"
    names = _shared(answer)
    assert ("listing", "data") in names and not [n for n in names if n[1] == "data/file.txt"], names


def test_blocks_answers_any_file_and_never_raises(root: Path, start: Callable[..., Send]) -> None:
    (root / "deck.pptx").write_bytes(b"PK\x03\x04\x00\xff\xfe\x00binary\n\x00")
    (root / "broken.py").write_text("def (:\n")
    (root / "latin.py").write_bytes(b"x = '\xe9'\n")
    (root / "cookie.py").write_bytes(b"# coding: nonsense\nx = 1\n")
    (root / "empty.py").write_text("")
    (root / "folder.py").mkdir()
    names = ["deck.pptx", "broken.py", "latin.py", "cookie.py", "empty.py", "folder.py", "app.py\0"]
    send = start()
    files = send("blocks", files=names)["files"]
    assert list(files) == names
    for name in names[:-2]:
        assert files[name] == [{"kind": "read", "path": name}], name
    assert send("blocks", files=["app.py"])["files"]["app.py"][0]["kind"] == "block"


@pytest.mark.parametrize(
    "reading",
    [
        "open('lib.py').read()",
        "ast.parse(pathlib.Path('lib.py').read_text())",
        "os.close(os.open('lib.py', os.O_RDONLY))",
        "inspect.getsource(lib)",
        "linecache.getlines(lib.__file__)",
    ],
)
def test_a_file_read_as_data_is_held_whole(root: Path, start: Callable[..., Send], reading: str) -> None:
    (root / "lib.py").write_text(_LIB)
    (root / "test_read.py").write_text(
        "import ast, inspect, linecache, os, pathlib\nimport lib\n\n"
        "def test_runs():\n    assert lib.first() == 1\n\n"
        f"def test_reads():\n    {reading}\n"
    )
    send = start()
    for asked in (("test_runs", "test_reads"), ("test_reads",)):
        answer = _piece(send, "test_read.py", *asked)["test_reads"]
        assert answer["outcome"] == "pass", answer
        kinds = {e["kind"] for e in answer["consumed"] if e.get("path") == "lib.py"}
        assert "read" in kinds, (asked, kinds)


def test_a_file_only_imported_is_held_by_blocks(root: Path, start: Callable[..., Send]) -> None:
    (root / "lib.py").write_text(_LIB)
    (root / "test_only.py").write_text(
        "import lib\n\ndef test_runs():\n    assert lib.first() == 1\n\ndef test_wrong():\n    assert lib.second() == 0\n"
    )
    send = start()
    for answer in _piece(send, "test_only.py").values():
        read = {e["path"] for e in answer["consumed"] if e["kind"] == "read"}
        assert not read & {"lib.py", "test_only.py"}, read


def _bind(send: Send, slot: str) -> bytes | None:
    value = send("bind", id=slot, slot=slot)["value"]
    return None if value is None else base64.b64decode(value)


def test_every_answer_consumes_the_prover_and_protocol_versions(root: Path, tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[1] / "testtorrent"
    copy = tmp_path / "other" / "testtorrent"
    shutil.copytree(source, copy, ignore=shutil.ignore_patterns("__pycache__"))
    with (copy / "consumed.py").open("a") as edited:
        edited.write("\n# a fix to what is observed\n")
    slots = ["package:testtorrent", "package:testtorrent-protocol"]
    values = []
    for path in (source.parent, copy.parent):
        requests = [{"type": "hello", "protocol": 1, "root": str(root)}]
        requests += [{"type": "bind", "id": s, "slot": s} for s in slots]
        replies = subprocess.run(
            [sys.executable, "-m", "testtorrent.prover"],
            input="".join(json.dumps(r) + "\n" for r in requests),
            capture_output=True, text=True, check=True, cwd=path,
            env={**os.environ, "PYTHONPATH": str(path)},
        ).stdout.splitlines()
        ready, *bound = map(json.loads, replies)
        assert set(slots) <= set(ready["always"]), ready
        values.append([b["value"] for b in bound])
    assert values[0][0] != values[1][0] and values[0][1] == values[1][1] and all(values[0])


def _answer(root: Path, send: Send, body: str) -> dict[str, Any]:
    (root / "test_probe.py").write_text(f"import os\n\ndef test_probe():\n{textwrap.indent(body, '    ')}\n")
    answer = _piece(send, "test_probe.py")["test_probe"]
    assert answer["outcome"] == "pass", answer
    return answer


def _covered(answer: dict[str, Any], kind: str, name: str) -> bool:
    return bool(answer.get("not_shared")) or (kind, name) in {(e["kind"], e.get("path") or e.get("name")) for e in answer["consumed"]}


def _changes(start: Callable[..., Send], slot: str, change: Callable[[], object]) -> bool:
    """Whether another prover binds another value after `change`."""
    before = _bind(start(), slot)
    change()
    return _bind(start(), slot) != before


def test_project_code_imported_before_the_watch_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "sitecustomize.py").write_text("LIMIT = 1\n")
    assert _answer(root, start(path=str(root)), "pass").get("not_shared")


def test_a_data_file_in_a_cache_directory_is_not_dropped(root: Path, start: Callable[..., Send]) -> None:
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "data.json").write_text("{}")
    answer = _answer(root, start(), "open('__pycache__/data.json').read()")
    assert _covered(answer, "read", "__pycache__/data.json")


def test_an_internal_error_is_a_reply_and_the_prover_goes_on(start: Callable[..., Send]) -> None:
    send = start()
    reply = send("bind", id="x", slot="nothing:known")
    assert reply["type"] == "error" and "nothing:known" in reply["reason"], reply
    assert send("goals")["files"]


def test_the_repository_directory_is_left_out_of_every_root(root: Path, start: Callable[..., Send]) -> None:
    assert ".git" in start()("hello", protocol=1, root=str(root))["omit"]


@pytest.mark.parametrize(
    "body",
    [
        # A daemon thread that outlives the test.
        "done = threading.Event()\n"
        "def read():\n    open('data.txt').read()\n    done.set()\n    time.sleep(60)\n"
        "threading.Thread(target=read, daemon=True).start()\nassert done.wait(10)",
        # A child process still running at the end.
        "back, there = os.pipe()\n"
        "if os.fork() == 0:\n"
        "    open('data.txt').read()\n    os.write(there, b'.')\n    time.sleep(20)\n    os._exit(0)\n"
        "assert os.read(back, 1)",
    ],
)
def test_what_still_runs_at_the_end_is_shared_with_its_reads(
    root: Path, start: Callable[..., Send], body: str
) -> None:
    (root / "data.txt").write_text("1")
    answer = _answer(root, start(), "import threading, time\n" + body)
    assert not answer.get("not_shared"), answer
    assert _covered(answer, "read", "data.txt"), answer


def test_a_thread_pool_started_at_import_is_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "pool.py").write_text(
        "from concurrent.futures import ThreadPoolExecutor\n"
        "POOL = ThreadPoolExecutor(8)\nlist(POOL.map(abs, range(8)))\n"
    )
    answer = _answer(root, start(), "import pool")
    assert not answer.get("not_shared"), answer


def test_a_process_the_trace_did_not_follow_is_not_shared(root: Path, tmp_path_factory: pytest.TempPathFactory, start: Callable[..., Send]) -> None:
    site = tmp_path_factory.mktemp("site")
    (site / "sitecustomize.py").write_text(
        "import os, subprocess\n"
        "os.register_at_fork(after_in_child=lambda: subprocess.Popen(['sleep', '5']))\n"
    )
    answer = _answer(root, start(path=str(site)), "pass")
    assert answer.get("not_shared") == "a process started before the trace", answer


@pytest.mark.parametrize("config", ["pytest.ini", "pyproject.toml"])
def test_the_repositorys_own_testmon_options_are_off(root: Path, start: Callable[..., Send], config: str) -> None:
    header = "[tool.pytest.ini_options]" if config.endswith("toml") else "[pytest]"
    options = "--testmon --testmon-env=x -q -rs"
    (root / config).write_text(f"{header}\naddopts = '{options}'\n".replace("'", '"' if config.endswith("toml") else ""))
    send = start()
    assert len(send("collect", file="test_sum.py")["tests"]) == 5
    answers = _piece(send, "test_sum.py", "test_sum", "test_env")
    assert {a["outcome"] for a in answers.values()} == {"pass"}, answers
    assert not answers["test_sum"].get("not_shared"), answers
    assert not (root / ".testmondata").exists()


def test_a_process_cloned_out_of_the_trace_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    number = {"x86_64": 56, "aarch64": 220}[platform.machine()]
    body = f"import ctypes\nif ctypes.CDLL(None).syscall({number}, 0x00800000 | 17, 0, 0, 0, 0) == 0:\n    os._exit(0)"
    assert _answer(root, start(), body).get("not_shared") == "a process the trace did not follow"


def test_one_files_run_costs_at_most_twice_plain_pytest(root: Path, start: Callable[..., Send]) -> None:
    (root / "heavy").mkdir()
    (root / "heavy/__init__.py").write_text("")
    body = "".join(f"def f{n}(x):\n    return x + {n}\n\n\n" for n in range(40))
    for module in range(200):
        (root / f"heavy/m{module}.py").write_text(body)
    (root / "test_heavy.py").write_text(
        "import os\nimport time\n\nimport pytest\n" + "".join(f"import heavy.m{module}\n" for module in range(200))
        # Waiting, and system calls that name no file, as thread pools make them.
        + "\n@pytest.mark.parametrize('n', range(25))\ndef test_n(n):\n    time.sleep(0.04)\n"
        + "    back, there = os.pipe()\n    for _ in range(2000):\n        os.write(there, b'.')\n        os.read(back, 1)\n"
    )
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:pytest-testmon", "test_heavy.py"]

    def plain() -> float:
        started = time.monotonic()
        subprocess.run(command, cwd=root, check=True, capture_output=True)
        return time.monotonic() - started

    send = start()
    tests = send("collect", file="test_heavy.py")["tests"]

    def prove() -> tuple[float, dict[str, Any]]:
        started = time.monotonic()
        reply = send("ask_piece", piece="test_heavy.py", asks=[{"id": t, "test": t} for t in tests])
        return time.monotonic() - started, reply

    plain()  # warm the page cache for both sides
    alone = min(plain(), plain())
    watched, reply = min(prove(), prove(), key=lambda run: run[0])
    assert {a["outcome"] for a in reply["answers"]} == {"pass"} and not reply["answers"][0].get("not_shared")
    assert watched <= 2 * alone, f"{watched:.2f}s against {alone:.2f}s of plain pytest"


def test_collect_reports_what_the_list_of_tests_consumed(root: Path, start: Callable[..., Send]) -> None:
    (root / "cases.py").write_text("NAMES = ['a', 'b']\n")
    (root / "cases.txt").write_text("c d")
    (root / "conftest.py").write_text(
        "def pytest_generate_tests(metafunc):\n"
        "    if 'row' in metafunc.fixturenames:\n"
        "        metafunc.parametrize('row', open('cases.txt').read().split())\n"
    )
    (root / "test_list.py").write_text(
        "import pytest\nimport cases\n\n@pytest.mark.parametrize('name', cases.NAMES)\ndef test_name(name):\n    pass\n\n"
        "def test_row(row):\n    pass\n"
    )
    send = start()
    reply = send("collect", file="test_list.py")
    assert len(reply["tests"]) == 4 and not reply.get("not_shared"), reply
    assert _blocks(reply, "cases.py") and _blocks(reply, "conftest.py") and _blocks(reply, "test_list.py"), reply
    assert _covered(reply, "read", "cases.txt"), reply
    assert set(send("hello", protocol=1, root=str(root))["always"]) <= {f"{e['kind']}:{e.get('name')}" for e in reply["consumed"]}


def test_a_collection_that_was_not_watched_through_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "sitecustomize.py").write_text("LIMIT = 1\n")
    (root / "test_child.py").write_text("def test_child():\n    pass\n")
    reply = start(path=str(root))("collect", file="test_child.py")
    assert reply["not_shared"] and "consumed" not in reply and reply["tests"], reply


@pytest.mark.parametrize("directory", ["ignored", "__pycache__"])
def test_a_new_file_that_would_shadow_an_import_changes_a_consumed_name(
    root: Path, start: Callable[..., Send], directory: str
) -> None:
    (root / ".gitignore").write_text("ignored/\n")
    (root / directory).mkdir()
    (root / "conftest.py").write_text(f"import sys\nsys.path.insert(0, '{directory}')\n")
    answer = _answer(root, start(), "import app")
    assert _covered(answer, "listing", directory), answer["consumed"]


def test_a_run_that_is_not_shared_parses_no_file(root: Path, start: Callable[..., Send]) -> None:
    (root / "big").mkdir()
    body = "".join(f"def f{n}(x):\n    return [x + {n} for _ in (x, x) if x or not x]\n\n\n" for n in range(300))
    for module in range(100):
        (root / f"big/m{module}.py").write_text(body)
    (root / "test_big.py").write_text(
        "import time\n" + "".join(f"import big.m{module}\n" for module in range(100))
        + "\ndef test_child():\n    time.sleep(1)\n"
    )
    send = start(environment="")
    (test,) = send("collect", file="test_big.py")["tests"]
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:pytest-testmon", "test_big.py"]
    started = time.monotonic()
    subprocess.run(command, cwd=root, check=True, capture_output=True)
    alone = time.monotonic() - started
    started = time.monotonic()
    reply = send("ask_piece", piece="test_big.py", asks=[{"id": test, "test": test}])
    watched = time.monotonic() - started
    assert reply["answers"][0]["not_shared"]
    assert watched <= 2 * alone, f"{watched:.2f}s against {alone:.2f}s of plain pytest"


def _shared(answer: dict[str, Any]) -> set[tuple[str, str]]:
    assert not answer.get("not_shared"), answer
    return {(e["kind"], e.get("path") or e.get("name")) for e in answer["consumed"]}


@pytest.mark.parametrize(
    "body",
    [
        # A closed port of this machine: a telemetry agent that is not there.
        "import socket\ns = socket.socket()\nassert s.connect_ex(('127.0.0.1', 9))\ns.close()",
        "s = __import__('socket').socket(__import__('socket').AF_INET6)\ns.bind(('::1', 0))\ns.getsockname()",
        "assert 'GREETING' in list(os.environ) and dict(os.environ) and os.environ.copy()",
        "assert open('/etc/hosts').read() and os.listdir('/proc/self/fd')\nos.path.exists(os.path.expanduser('~/.aws'))",
        "import subprocess\nsubprocess.run(['true'], check=True)",
    ],
)
def test_what_is_outside_the_tree_is_the_environment(root: Path, start: Callable[..., Send], body: str) -> None:
    names = _shared(_answer(root, start(), body))
    assert ("env", "TESTTORRENT_ENVIRONMENT") in names
    assert not [n for _, n in names if n.startswith(("/", "..", "system:", "there:")) or n in ("127.0.0.1", "::1", "lo")]
    assert ("env", "*") not in names


def test_a_project_data_file_is_consumed(root: Path, start: Callable[..., Send]) -> None:
    (root / "data.json").write_text("{}")
    assert ("read", "data.json") in _shared(_answer(root, start(), "open('data.json').read()"))


def test_a_path_is_taken_from_the_processs_own_directory(root: Path, start: Callable[..., Send]) -> None:
    (root / "sub").mkdir()
    (root / "sub/data.txt").write_text("1")
    body = "import subprocess\nsubprocess.run('cd sub && cat data.txt', shell=True, check=True)"
    assert ("read", "sub/data.txt") in _shared(_answer(root, start(), body))


def test_a_program_that_imports_a_compiled_module_consumes_its_source(
    root: Path, start: Callable[..., Send]
) -> None:
    (root / "lib.py").write_text(_LIB)
    subprocess.run([sys.executable, "-c", "import lib"], cwd=root, check=True)
    body = "import subprocess, sys\nimport lib\nsubprocess.run([sys.executable, '-c', 'import lib'], check=True)"
    assert ("read", "lib.py") in _shared(_answer(root, start(), body))


def test_without_an_environment_value_nothing_is_shared_for_one_reason(
    root: Path, start: Callable[..., Send]
) -> None:
    send = start(environment="")
    reason = send("hello", protocol=1, root=str(root))["sharing"]
    assert "environment" in reason
    assert {a.get("not_shared") for a in _piece(send).values() if a["outcome"] != "not_run"} == {reason}
    assert send("collect", file="test_sum.py")["not_shared"] == reason


def test_another_environment_value_is_another_value(root: Path, start: Callable[..., Send]) -> None:
    slot = "env:TESTTORRENT_ENVIRONMENT"
    first, same, other = (_bind(start(environment=v), slot) for v in ("image-1", "image-1", "image-2"))
    assert first == same != other
    given = start("--environment", "image-2", environment="image-1")
    assert _bind(given, slot) == other
    assert not _piece(given, "test_other.py")["test_other"].get("not_shared")


def test_a_distribution_installed_later_is_another_environment(root: Path, start: Callable[..., Send]) -> None:
    info = Path(sysconfig.get_paths()["purelib"]) / "tt_optional-1.0.dist-info"

    def install() -> None:
        info.mkdir()
        (info / "METADATA").write_text("Name: tt-optional\nVersion: 1.0\n")

    try:
        before = _bind(start(), "env:TESTTORRENT_ENVIRONMENT")
        install()
        assert _bind(start(), "env:TESTTORRENT_ENVIRONMENT") != before
    finally:
        shutil.rmtree(info, ignore_errors=True)


def test_a_file_executed_by_two_pieces_is_cut_once(root: Path, start: Callable[..., Send]) -> None:
    (root / "big").mkdir()
    body = "".join(f"def f{n}(x):\n    return [x + {n} for _ in (x, x) if x or not x]\n\n\n" for n in range(300))
    for module in range(100):
        (root / f"big/m{module}.py").write_text(body)
    imports = "".join(f"import big.m{module}\n" for module in range(100))
    source = "import time\n" + imports + "\ndef test_big():\n    time.sleep(0.5)\n"
    for name in ("test_one.py", "test_two.py"):
        (root / name).write_text(source)
    send = start()
    assert _piece(send, "test_one.py")["test_big"]["consumed"]
    (test,) = send("collect", file="test_two.py")["tests"]
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:pytest-testmon", "test_two.py"]
    subprocess.run(command, cwd=root, check=True, capture_output=True)
    started = time.monotonic()
    subprocess.run(command, cwd=root, check=True, capture_output=True)
    alone = time.monotonic() - started
    started = time.monotonic()
    reply = send("ask_piece", piece="test_two.py", asks=[{"id": test, "test": test}])
    watched = time.monotonic() - started
    assert reply["answers"][0]["consumed"]
    assert watched <= 2 * alone, f"{watched:.2f}s against {alone:.2f}s of plain pytest"


def _long_tree(root: Path, modules: int) -> list[str]:
    """Modules with names so long that naming a few hundred of them overflows a line."""
    package = f"{'p' * 200}.{'q' * 200}"
    directory = root / package.replace(".", "/")
    directory.mkdir(parents=True)
    names = [f"m{n}{'r' * 200}" for n in range(modules)]
    for name in names:
        (directory / f"{name}.py").write_text("X = 1\n")
    return [f"{package}.{name}" for name in names]


def _entry_set(entries: list[dict[str, str]]) -> set[str]:
    return {json.dumps(e, sort_keys=True) for e in entries}


def _dir(entry: dict[str, str]) -> str:
    return os.path.dirname(entry.get("path") or (entry["name"].rpartition("#")[0] if entry["kind"] == "block" else ""))


def _lines_of(lines: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {line["id"]: line for line in lines if line["type"] == "set"}


def _reached(lines: list[dict[str, Any]], label: str) -> list[dict[str, str]]:
    line = _lines_of(lines)[label]
    return line["consumed"] + [e for child in line.get("sets", []) for e in _reached(lines, child)]


def _content(lines: list[dict[str, Any]], label: str) -> str:
    """What a set is, whatever the labels of one reply: its entries and what the sets it names are."""
    line = _lines_of(lines)[label]
    return json.dumps([line["consumed"], sorted(_content(lines, child) for child in line.get("sets", []))])


def _subtree(lines: list[dict[str, Any]], directory: str) -> set[str]:
    sets = _lines_of(lines)
    return {_content(lines, s) for s, line in sets.items() if any(_dir(e) == directory for e in line["consumed"])}


def test_one_label_stands_for_all_that_the_tests_share(root: Path, start: Callable[..., Send]) -> None:
    modules = [
        f"{directory}/{name}.py" for directory in ("pkg", "pkg/mid", "pkg/mid/leaf") for name in ("__init__", "one")
    ]
    (root / "pkg/mid/leaf").mkdir(parents=True)
    for module in modules:
        (root / module).write_text("def f():\n    return 1\n")
    for name in ("test_a.py", "test_b.py"):
        (root / name).write_text(
            "import pytest\nimport pkg.one, pkg.mid.one, pkg.mid.leaf.one\n\n"
            "@pytest.mark.parametrize('n', range(30))\ndef test_n(n):\n    assert pkg.mid.leaf.one.f\n"
        )
    send = start()
    replies = []
    for file in ("test_a.py", "test_b.py"):
        tests = send("collect", file=file)["tests"]
        replies.append(send("ask_piece", piece=file, asks=[{"id": t, "test": t} for t in tests]))
    for reply in replies:
        answers = [line for line in reply["lines"] if line["type"] == "answer"]
        labels = {tuple(a["sets"]) for a in answers}
        assert len(answers) == 30 and len(labels) == 1 and len(next(iter(labels))) == 1, labels
        assert all(len(a["consumed"]) <= 2 for a in answers)
        # The root's label reaches every set sent, and every entry once: the flat list.
        reached = _reached(reply["lines"], next(iter(labels))[0])
        flat = [e for line in _lines_of(reply["lines"]).values() for e in line["consumed"]]
        assert sorted(map(json.dumps, reached)) == sorted(map(json.dumps, flat))
        assert len(_entry_set(reached)) == len(reached)
        named = {e.get("path") or e["name"].rpartition("#")[0] for e in reached if e["kind"] in ("block", "read")}
        assert set(modules) <= named, named
    first, second = (_subtree(reply["lines"], "pkg") for reply in replies)
    assert first == second and len(first) == 1, (first, second)


def test_what_every_test_consumed_is_sent_once_in_sets(root: Path, start: Callable[..., Send]) -> None:
    modules = _long_tree(root, 1800)
    (root / "lib.py").write_text("".join(f"def f{n}():\n    return {n}\n\n\n" for n in range(30)))
    (root / "test_many.py").write_text(
        "import pytest\nimport lib\n" + "".join(f"import {m}\n" for m in modules[:900])
        + "\n@pytest.mark.parametrize('n', range(30))\ndef test_n(n):\n    assert getattr(lib, f'f{n}')() == n\n"
        + "\ndef test_lazy():\n" + "".join(f"    import {m}\n" for m in modules[900:])
    )
    send = start()
    tests = send("collect", file="test_many.py")["tests"]
    reply = send("ask_piece", piece="test_many.py", asks=[{"id": t, "test": t} for t in tests])
    lines = reply["lines"]
    kinds = [line["type"] for line in lines]
    assert kinds == ["set"] * kinds.count("set") + ["answer"] * 31 + ["end"], kinds
    sets = {line["id"]: line["consumed"] for line in lines if line["type"] == "set"}
    answers = {line["id"].split("::")[1]: line for line in lines if line["type"] == "answer"}
    common = answers["test_n[0]"]["sets"]
    assert len(common) == 1 and all(answers[f"test_n[{n}]"]["sets"] == common for n in range(30))
    # The lazy test's own imports are too long for its line: sets that only it names.
    assert answers["test_lazy"]["sets"][:1] == common and len(answers["test_lazy"]["sets"]) == 2
    assert all(len(a["consumed"]) <= 2 for a in answers.values())
    sent = _reached(reply["lines"], common[0])
    assert len(_entry_set(sent)) == len(sent) >= 900
    # One directory to a set.
    for label, entries in sets.items():
        assert len({_dir(e) for e in entries}) <= 1, label
    # What a test needs is what it needs asked alone.
    for name in ("test_n[3]", "test_lazy"):
        test = f"test_many.py::{name}"
        (alone,) = send("ask_piece", piece="test_many.py", asks=[{"id": test, "test": test}])["answers"]
        (together,) = [a for a in reply["answers"] if a["id"] == test]
        assert _entry_set(alone["consumed"]) == _entry_set(together["consumed"]), name


def test_a_collection_too_long_for_a_line_comes_in_sets(root: Path, start: Callable[..., Send]) -> None:
    modules = _long_tree(root, 1800)
    (root / "test_many.py").write_text("".join(f"import {m}\n" for m in modules) + "def test_one():\n    pass\n")
    reply = start()("collect", file="test_many.py")
    kinds = [line["type"] for line in reply["lines"]]
    assert kinds == ["set"] * (len(kinds) - 3) + ["test", "collected", "end"] and len(kinds) > 4, kinds
    assert len(reply["consumed"]) >= 1800 and not reply["lines"][-2]["consumed"]
    # One directory too long for a line: its set holds only the sets it was split into.
    split = [line for line in reply["lines"] if line["type"] == "set" and not line["consumed"]]
    assert len(split) == 1 and len(split[0]["sets"]) > 1, [len(line["consumed"]) for line in split]


def test_each_reply_that_lists_is_one_line_an_item(root: Path, start: Callable[..., Send]) -> None:
    send = start()
    assert [line["type"] for line in send("goals")["lines"]] == ["goal", "goal", "end"]
    assert [line["type"] for line in send("blocks", files=["app.py", "gone.py"])["lines"]] == ["parts", "parts", "end"]
    (root / "test_broken.py").write_text("import nothing_here\n")
    last = send("collect", file="test_broken.py")["lines"]
    assert [line["type"] for line in last] == ["collected", "end"] and last[0]["error"] and last[0]["not_shared"], last


def test_two_files_that_import_a_package_send_the_same_sets_for_it(root: Path, start: Callable[..., Send]) -> None:
    (root / "pkg/sub").mkdir(parents=True)
    for module in ("pkg/__init__.py", "pkg/one.py", "pkg/sub/__init__.py", "pkg/sub/two.py"):
        (root / module).write_text("def f():\n    return 1\n")
    (root / "test_a.py").write_text("import pkg.one, pkg.sub.two\n\ndef test_a():\n    assert pkg.one.f\n")
    (root / "test_b.py").write_text("import os\nimport pkg.sub.two, pkg.one\n\ndef test_b():\n    assert os\n\ndef test_c():\n    pass\n")
    send = start()

    first, second = (_subtree(send("collect", file=f"test_{n}.py")["lines"], "pkg") for n in "ab")
    assert first == second and len(first) == 1, (first, second)
    asked = [
        _subtree(send("ask_piece", piece=f, asks=[{"id": t, "test": t} for t in send("collect", file=f)["tests"]])["lines"], "pkg")
        for f in ("test_a.py", "test_b.py")
    ]
    assert asked[0] == asked[1] == first, asked


def _looks(root: Path, start: Callable[..., Send], body: str) -> set[str]:
    """The directories whose listings this body adds to what a plain test lists, which is the top ones."""
    send = start()
    plain = {p for k, p in _shared(_answer(root, send, "pass")) if k == "listing"}
    names = _shared(_answer(root, send, body))
    assert not [n for n in names if n[0] in ("absent", "exists")], names
    return {p for k, p in names if k == "listing"} - plain


@pytest.mark.parametrize(
    "looked,listed",
    [
        ("box/a/b/c.py", {"box/a/b"}),
        ("box/a/gone/c.py", {"box/a"}),
        ("box/a/b/file.txt/under", {"box/a/b"}),
        ("box/a/b/file.txt", {"box/a/b"}),
        ("box/a/b/dangling", {"box/a/b", "box/c"}),
        ("box/a/b/outside", {"box/a/b"}),
        ("/etc/nothing_here", set()),
        ("../nothing_here", set()),
    ],
)
def test_a_look_is_the_listing_that_decides_it(
    root: Path, start: Callable[..., Send], looked: str, listed: set[str]
) -> None:
    (root / "box/a/b").mkdir(parents=True)
    (root / "box/c").mkdir()
    (root / "box/a/b/file.txt").write_text("1")
    (root / "box/a/b/dangling").symlink_to("../../c/nowhere")
    (root / "box/a/b/outside").symlink_to("/nowhere/at/all")
    assert _looks(root, start, f"os.path.exists('{looked}')") == listed


def test_a_look_under_a_directory_the_run_made_is_the_listing_above_it(root: Path, start: Callable[..., Send]) -> None:
    (root / "box/a").mkdir(parents=True)
    body = "os.makedirs('box/a/made/deep', exist_ok=True)\nos.path.exists('box/a/made/deep/gone')"
    assert _looks(root, start, body) == {"box/a"}


def test_a_look_a_consumed_file_makes_certain_adds_nothing(root: Path, start: Callable[..., Send]) -> None:
    (root / "a").mkdir()
    (root / "a/read.txt").write_text("1")
    assert _looks(root, start, "open('a/read.txt').read()\nos.path.exists('a/read.txt')\nos.path.isdir('a')") == set()


def test_many_files_are_collected_in_one_session(root: Path, start: Callable[..., Send]) -> None:
    log = Path(tempfile.mkdtemp()) / "imports"
    (root / "conftest.py").write_text(f"with open('{log}', 'a') as log:\n    log.write('x')\n")
    (root / "slow.py").write_text("import time\ntime.sleep(0.3)\nNAMES = ['a', 'b']\n")
    files = [f"test_many_{n}.py" for n in range(50)]
    for file in files:
        (root / file).write_text(
            "import pytest\nimport slow\n\n@pytest.mark.parametrize('name', slow.NAMES)\ndef test_name(name):\n    pass\n"
        )
    (root / "test_broken.py").write_text("import nothing_here\n")
    asked = [*files[:25], "test_broken.py", "test_gone.py", *files[25:]]
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:pytest-testmon"]
    started = time.monotonic()
    subprocess.run([*command, "--collect-only", *files], cwd=root, check=True, capture_output=True)
    alone = time.monotonic() - started
    log.write_text("")
    send = start()
    started = time.monotonic()
    reply = send("collect", files=asked)
    watched = time.monotonic() - started
    assert log.read_text() == "x"
    assert watched <= 3 * alone + 1, f"{watched:.2f}s against {alone:.2f}s of plain --collect-only"
    found = reply["files"]
    assert list(found) == asked
    for file in files:
        assert found[file]["tests"] == [f"{file}::test_name[a]", f"{file}::test_name[b]"] and "error" not in found[file]
        assert _blocks(found[file], "slow.py") and _blocks(found[file], file), file
    for file in ("test_broken.py", "test_gone.py"):
        assert found[file]["tests"] == [] and found[file]["error"] and found[file]["not_shared"], found[file]
    # Imports are paid once: which file used one is not observable, so every file consumes the session's.
    assert len({json.dumps(line["sets"]) for line in reply["lines"] if line.get("sets") and line["type"] == "collected"}) == 1


def _asked(send: Send, file: str) -> dict[str, Any]:
    tests = send("collect", file=file)["tests"]
    return send("ask_piece", piece=file, asks=[{"id": t, "test": t} for t in tests])


def test_a_directory_the_run_makes_is_an_output(root: Path, start: Callable[..., Send]) -> None:
    (root / "conftest.py").write_text("import os\nos.makedirs('.mem-reports', exist_ok=True)\n")
    (root / "test_one.py").write_text("def test_one():\n    pass\n")
    send = start()
    collected = send("collect", file="test_one.py")
    assert collected["wrote"] == [".mem-reports"] and not collected.get("not_shared"), collected
    (root / ".mem-reports").rmdir()
    ask = [{"id": test, "test": test} for test in collected["tests"]]
    reply = send("ask_piece", piece="test_one.py", asks=ask)
    assert reply["wrote"] == [".mem-reports"] and [line["type"] for line in reply["lines"]][-2:] == ["wrote", "end"]
    assert _shared(reply["answers"][0])


def test_what_the_run_writes_is_not_a_change(root: Path, start: Callable[..., Send]) -> None:
    (root / "data.txt").write_text("1")
    (root / "old.txt").write_text("1")
    (root / "test_write.py").write_text(
        "import os\n\ndef test_write():\n"
        "    assert open('data.txt').read()\n    open('data.txt', 'a').write('2')\n"
        "    open('out.txt', 'w').write('x')\n    assert open('out.txt').read() == 'x'\n"
        "    assert open('old.txt').read()\n    os.replace('old.txt', 'new.txt')\n"
        "    open('gen.py', 'w').write('def f():\\n    return 1\\n')\n    import gen\n    assert gen.f()\n"
    )
    reply = _asked(start(), "test_write.py")
    (answer,) = reply["answers"]
    assert answer["outcome"] == "pass", answer
    names = _shared(answer)
    # `gen.py` was not there: only the listing it was looked for in.
    assert {("read", "data.txt"), ("read", "old.txt"), ("listing", ".")} <= names, names
    assert not [n for k, n in names if n == "gen.py"], names
    assert not [n for k, n in names if k == "block" and n.startswith("gen.py")], names
    assert set(reply["wrote"]) == {"data.txt", "out.txt", "old.txt", "new.txt", "gen.py"}, reply["wrote"]


def test_a_cache_the_run_writes_is_neither_consumed_nor_named(root: Path, start: Callable[..., Send]) -> None:
    body = "for d in ('__pycache__', '.pytest_cache'):\n    os.makedirs(d, exist_ok=True)\n    open(d + '/x', 'w').write('1')"
    (root / "test_probe.py").write_text(f"import os\n\ndef test_probe():\n{textwrap.indent(body, '    ')}\n")
    reply = _asked(start(), "test_probe.py")
    assert reply["wrote"] == [] and not [n for _, n in _shared(reply["answers"][0]) if "cache" in n]


def test_an_edit_from_outside_during_the_run_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "data.txt").write_text("1")
    ready = Path(tempfile.mkdtemp()) / "read"
    (root / "test_slow.py").write_text(
        "import time\n\ndef test_slow():\n    open('data.txt').read()\n"
        f"    open('{ready}', 'w').write('x')\n    time.sleep(3)\n"
    )
    send = start()
    tests = send("collect", file="test_slow.py")["tests"]

    def edit() -> None:
        while not ready.exists():
            time.sleep(0.05)
        (root / "data.txt").write_text("2")

    other = threading.Thread(target=edit, daemon=True)
    other.start()
    (answer,) = send("ask_piece", piece="test_slow.py", asks=[{"id": t, "test": t} for t in tests])["answers"]
    assert answer["not_shared"] == "a file changed while the question ran: data.txt", answer


def _venv(root: Path) -> tuple[str, Path]:
    """A virtual environment inside the tree with one installed package; it sees the tools of this one."""
    subprocess.run(
        [sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(root / ".venv")], check=True
    )
    (site,) = (root / ".venv/lib").glob("python*/site-packages")
    (site / "tt_pkg.py").write_text("def f():\n    return 1\n")
    (site / "tt_pkg-1.0.dist-info").mkdir()
    (site / "tt_pkg-1.0.dist-info/METADATA").write_text("Name: tt-pkg\nVersion: 1.0\n")
    return str(root / ".venv/bin/python"), site


def test_an_environment_inside_the_tree_is_not_part_of_it(root: Path, start: Callable[..., Send]) -> None:
    python, site = _venv(root)
    send = start(python=python)
    assert ".venv" in send.ready["omit"], send.ready["omit"]
    names = _shared(_answer(root, send, "import tt_pkg\nassert tt_pkg.f() == 1"))
    assert not [n for _, n in names if ".venv" in n], names
    slot = "env:TESTTORRENT_ENVIRONMENT"
    before = _bind(send, slot)
    (site / "tt_pkg-1.0.dist-info/METADATA").write_text("Name: tt-pkg\nVersion: 2.0\n")
    assert _bind(start(python=python), slot) != before


def test_an_environment_whose_name_the_tree_also_uses_is_omitted_by_path(
    root: Path, start: Callable[..., Send]
) -> None:
    python, _ = _venv(root)
    (root / "src/.venv").mkdir(parents=True)
    (root / "src/.venv/data.txt").write_text("1")
    send = start(python=python)
    assert "./.venv" in send.ready["omit"] and ".venv" not in send.ready["omit"], send.ready["omit"]
    assert ("read", "src/.venv/data.txt") in _shared(_answer(root, send, "open('src/.venv/data.txt').read()"))
