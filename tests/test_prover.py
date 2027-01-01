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


@pytest.fixture
def start(root: Path) -> Iterator[Callable[..., Send]]:
    started: list[subprocess.Popen[str]] = []

    def run(*options: str, path: str = "") -> Send:
        process = subprocess.Popen(
            [sys.executable, "-m", "testtorrent.prover", *options],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            env={**os.environ, "GREETING": "hi", "PYTHONPATH": f"{path}:{os.environ['PYTHONPATH']}".strip(":")},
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
    assert "package:cpython" in always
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
    assert "test_sum.py::test_wrong" in reply["unasked"]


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
    assert all(e["kind"] == "exists" for e in held), held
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
    assert files == {"bad.py": [{"kind": "read", "path": "bad.py"}], "gone.py": [{"kind": "absent", "path": "gone.py"}]}


def test_a_failing_test_names_what_it_consumed(start: Callable[..., Send]) -> None:
    assert _blocks(_piece(start(), "test_sum.py", "test_wrong")["test_wrong"], "app.py")


def test_a_run_names_the_values_it_consumed(root: Path, start: Callable[..., Send]) -> None:
    (root / "test_env.py").write_text("import os\ndef test_env():\n    os.environ.get('COLOUR')\n")
    answer = _piece(start(), "test_env.py")["test_env"]
    assert answer["outcome"] == "pass" and "COLOUR" in _names(answer)


def test_an_existence_check_consumes_presence_not_content(root: Path, start: Callable[..., Send]) -> None:
    (root / "data.txt").write_text("unread")
    (root / "test_there.py").write_text("import os\ndef test_there():\n    assert os.path.exists('data.txt')\n")
    answer = _piece(start(), "test_there.py")["test_there"]
    assert answer["outcome"] == "pass"
    assert [e["kind"] for e in answer["consumed"] if e.get("path") == "data.txt"] == ["exists"]


def test_a_subprocess_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "test_child.py").write_text("import subprocess\ndef test_child():\n    subprocess.run(['true'])\n")
    assert _piece(start(), "test_child.py")["test_child"]["not_shared"]


def test_an_answer_under_command_line_options_is_not_shared(start: Callable[..., Send]) -> None:
    assert _piece(start("-x"), "test_other.py")["test_other"]["not_shared"] == "command-line options"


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


@pytest.mark.parametrize(
    "body",
    [
        "import ctypes\nassert ctypes.CDLL(None).getenv(b'GREETING')",
        "import posix\nassert posix.environ.get(b'GREETING')",
        "assert os.environ._data.get(b'GREETING')",
        "assert b'GREETING=' in open('/proc/self/environ', 'rb').read()",
    ],
)
def test_the_environment_read_past_the_mapping(root: Path, start: Callable[..., Send], body: str) -> None:
    assert _covered(_answer(root, start(), body), "env", "*"), body


def test_a_plain_test_does_not_consume_the_whole_environment(root: Path, start: Callable[..., Send]) -> None:
    answer = _answer(root, start(), "assert os.environ['GREETING'] == 'hi'")
    assert not _covered(answer, "env", "*") and _covered(answer, "env", "GREETING")


def _changes(start: Callable[..., Send], slot: str, change: Callable[[], object]) -> bool:
    """Whether another prover binds another value after `change`."""
    before = _bind(start(), slot)
    change()
    return _bind(start(), slot) != before


@pytest.mark.parametrize("probe", ["read", "exists", "listdir"])
def test_a_file_under_a_system_directory_is_consumed(root: Path, start: Callable[..., Send], probe: str) -> None:
    system = Path(tempfile.mkdtemp(dir="/usr/local/share"))
    data = system / "data"
    data.write_text("one")
    body, target, change = {
        "read": (f"open('{data}').read()", data, lambda: data.write_text("two")),
        "exists": (f"assert os.path.exists('{data}')", data, data.unlink),
        "listdir": (f"assert os.listdir('{system}')", system, lambda: (system / "more").write_text("")),
    }[probe]
    answer = _answer(root, start(), body)
    slots = [n for n in _names(answer) if n.endswith(f":{target}")]
    assert answer.get("not_shared") or len(slots) == 1, answer
    if slots:
        assert _changes(start, f"package:{slots[0]}", change)
    shutil.rmtree(system)


def test_an_optional_dependency_installed_later_changes_a_consumed_value(
    root: Path, start: Callable[..., Send]
) -> None:
    body = "try:\n    import tt_optional\nexcept ImportError:\n    pass"
    assert "installed" in _names(_answer(root, start(), body))
    module = Path(sysconfig.get_paths()["purelib"]) / "tt_optional.py"
    try:
        assert _changes(start, "package:installed", lambda: module.write_text(""))
    finally:
        module.unlink(missing_ok=True)


def test_the_interpreters_own_files_are_part_of_its_value(start: Callable[..., Send]) -> None:
    module = Path(sysconfig.get_paths()["stdlib"]) / "tt_patched.py"
    try:
        assert _changes(start, "package:cpython", lambda: module.write_text("x = 1\n"))
    finally:
        module.unlink(missing_ok=True)


def test_project_code_imported_before_the_watch_is_not_shared(root: Path, start: Callable[..., Send]) -> None:
    (root / "sitecustomize.py").write_text("LIMIT = 1\n")
    assert _answer(root, start(path=str(root)), "pass").get("not_shared")


def test_a_data_file_in_a_cache_directory_is_not_dropped(root: Path, start: Callable[..., Send]) -> None:
    (root / "__pycache__").mkdir()
    (root / "__pycache__" / "data.json").write_text("{}")
    answer = _answer(root, start(), "open('__pycache__/data.json').read()")
    assert _covered(answer, "read", "__pycache__/data.json")


def test_native_third_party_code_consumes_the_whole_environment(root: Path, start: Callable[..., Send]) -> None:
    built = next(Path(sysconfig.get_paths()["platstdlib"], "lib-dynload").glob("_csv.*.so"))
    copied = Path(sysconfig.get_paths()["purelib"]) / "tt_native" / built.name
    copied.parent.mkdir()
    shutil.copy(built, copied)
    try:
        load = f"spec = u.spec_from_file_location('_csv', '{copied}')\nu.module_from_spec(spec)"
        assert _covered(_answer(root, start(), f"import importlib.util as u\n{load}"), "env", "*")
    finally:
        shutil.rmtree(copied.parent)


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


def test_the_processor_count_a_library_reads_is_consumed(root: Path, start: Callable[..., Send]) -> None:
    answer = _answer(root, start(), "open('/sys/devices/system/cpu/possible').read()")
    assert _covered(answer, "package", "system:/sys/devices/system/cpu/possible"), answer
    assert not answer.get("not_shared"), answer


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
    (root / "test_child.py").write_text("import subprocess\nsubprocess.run(['true'])\ndef test_child():\n    pass\n")
    reply = start()("collect", file="test_child.py")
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
        "import subprocess\nimport time\n" + "".join(f"import big.m{module}\n" for module in range(100))
        + "\ndef test_child():\n    time.sleep(1)\n    subprocess.run(['true'])\n"
    )
    send = start()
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
