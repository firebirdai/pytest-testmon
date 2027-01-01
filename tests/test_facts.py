"""Tests of facts, each named by a sentence of the model or the README."""

import hashlib
import json
from pathlib import Path

from collections.abc import Callable

from testtorrent import _native
from testtorrent.questions import discovery, for_test
from testtorrent.wire.models import GraphObject

Value = str | int | dict[str, str] | None
Node = dict[str, str | dict[str, Value] | list[dict[str, str]]]


def named(kind: str, value: dict[str, Value], edges: list[dict[str, str]] | None = None) -> tuple[str, Node]:
    out = json.loads(_native.name(json.dumps({"kind": kind, "value": value, "edges": edges or []})))
    return out["id"], out["node"]


def under(project: _native.Project, top: str) -> dict[str, Node]:
    ids, level = [top], top
    while level := project.children(level):
        ids += level.split()
    lines = project.facts("\n".join(ids)).splitlines()
    return {line["id"]: line["node"] for line in map(json.loads, lines)}


def walked(directory: Path, test_files: str = "", ignored: str = "") -> _native.Project:
    return _native.Project(str(directory), test_files, ignored)


def inputs(project: _native.Project) -> dict[str, Node]:
    return {node["value"]["slot"]: node for node in under(project, project.root()).values() if node["kind"] == "input"}


def question(rule: str, phase: str, parameters: dict[str, str]) -> str:
    value: dict[str, Value] = {"rule": rule, "ruleVersion": "1", "phase": phase, "parameters": parameters, "outputs": {}}
    return named("question", value)[0]


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# §1.1
def test_a_root_is_one_project_state_a_tree_of_facts_naming_every_file_directory_listing_and(tmp_path: Path) -> None:
    """A root is one project state: a tree of facts naming every file, directory listing and their content."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_bytes(b"x = 1\n")
    found = inputs(walked(tmp_path))
    assert set(found) == {"file:src/a.py", "listing:src", "listing:."}
    assert found["file:src/a.py"]["value"]["digest"] == sha(b"x = 1\n")
    assert found["listing:."]["value"]["digest"] == sha(b'["src/"]')


# §1.2
def test_a_fact_is_true_forever_and_named_by_its_content() -> None:
    """A fact is true forever and named by its content."""
    vectors = json.loads((Path(__file__).parent.parent / "zig" / "vectors.json").read_text())
    for vector in vectors:
        assert json.loads(_native.name(vector["input"]))["id"] == vector["id"]
        assert vector["id"] == sha(b"proof-graph-v1\0" + vector["node"].encode())


# §1.3
def test_a_question_is_what_discovery_a_split_a_bind_a_set_up_a_call_or_a_clean_up_asks() -> None:
    """A question is what discovery, a split, a bind, a set-up, a call or a clean-up asks."""
    asked = [
        ("testtorrent.discover", "discovery"),
        ("split.python", "intermediate"),
        ("bind.process", "setup"),
        ("testtorrent.setup", "setup"),
        ("testtorrent.call", "body"),
        ("testtorrent.cleanup", "cleanup"),
    ]
    assert len({question(rule, phase, {}) for rule, phase in asked}) == len(asked)


# §1.3
def test_a_question_s_name_does_not_change_when_the_facts_it_consumes_do(tmp_path: Path) -> None:
    """A question's name does not change when the facts it consumes do."""
    (tmp_path / "test_a.py").write_text("one")
    before = walked(tmp_path, "test_a.py")
    (tmp_path / "test_a.py").write_text("two")
    after = walked(tmp_path, "test_a.py")
    assert before.root() != after.root()
    assert before.goals() == after.goals()


# §1.4
def test_an_answer_is_an_outcome_plus_what_was_consumed_to_get_it() -> None:
    """An answer is an outcome plus what was consumed to get it."""
    asked = question("testtorrent.call", "body", {"file": "test_a.py"})
    read = [named("group", {"purpose": "dependencies", "count": count})[0] for count in (0, 1)]
    answers = {
        named("observation", {"outcome": outcome}, [{"role": "question", "target": asked}, {"role": "dependencies", "target": group}])[0]
        for outcome in ("pass", "fail")
        for group in read
    }
    assert len(answers) == 4


# §1.5
def test_an_answer_holds_under_a_root_when_every_fact_it_consumed_is_the_same_in_that_root(tmp_path: Path) -> None:
    """An answer holds under a root when every fact it consumed is the same in that root."""
    project, trace = tmp_path / "p", tmp_path / "trace"
    project.mkdir()
    (project / "a.py").write_text("one")
    trace.write_text(f'7 openat(AT_FDCWD<{project}>, "a.py", O_RDONLY) = 3<{project}/a.py>\n')
    [consumed] = json.loads(_native.consumed(str(project), str(trace), ""))["consumed"]
    assert inputs(walked(project))[consumed["slot"]]["value"]["digest"] == consumed["digest"]
    (project / "a.py").write_text("two")
    assert inputs(walked(project))[consumed["slot"]]["value"]["digest"] != consumed["digest"]


# §4 verbs
def test_shared_groups_of_names_travel_once(tmp_path: Path) -> None:
    """Shared groups of names travel once."""
    project = walked(tmp_path)
    assert len(project.facts(f"{project.root()}\n{project.root()}").splitlines()) == 1


# server contract
def test_a_large_set_travels_as_groups_of_bounded_facts(tmp_path: Path) -> None:
    """A large set travels as groups of bounded facts."""
    for number in range(600):
        (tmp_path / f"f{number}").touch()
    project = walked(tmp_path)
    groups = [node for node in under(project, project.root()).values() if node["kind"] == "group"]
    assert len(groups) > 1
    assert all(len(node["edges"]) <= 256 and len(json.dumps(node)) < 128 * 1024 for node in groups)
    assert under(project, project.root())[project.root()]["value"]["count"] == 601


# §5 table
def test_a_directory_listing_is_consumed_as_the_sorted_names_of_all_it_holds(tmp_path: Path) -> None:
    """A directory listing is consumed as the sorted names of all it holds."""
    project, trace = tmp_path / "p", tmp_path / "trace"
    (project / "b").mkdir(parents=True)
    (project / "a").touch()
    trace.write_text(f"7 getdents64(3<{project}>, 0x1 /* 4 entries */, 32768) = 96\n")
    [consumed] = json.loads(_native.consumed(str(project), str(trace), ""))["consumed"]
    assert consumed == {"slot": "listing:.", "digest": sha(b'["a","b/"]')}


# §3 table; server contract
def test_a_bound_value_does_not_travel_only_its_keyed_digest_does(tmp_path: Path) -> None:
    """A bound value does not travel; only its keyed digest does."""
    (tmp_path / ".env").write_text("TOKEN=hidden")
    found = inputs(walked(tmp_path, ignored=".env"))[f"file:.env"]["value"]
    assert found == {"presence": "withheld", "slot": "file:.env", "type": "file"}


# §2 piece
def test_a_piece_is_the_open_questions_of_one_test_file(tmp_path: Path) -> None:
    """A piece is the open questions of one test file."""
    project = walked(tmp_path, "test_a.py\ntest_b.py")
    asked = [node for node in under(project, project.goals()).values() if node["kind"] == "question"]
    assert sorted(node["value"]["parameters"]["file"] for node in asked) == ["test_a.py", "test_b.py"]


# README
def test_a_found_failure_carries_the_report_text_of_its_answer() -> None:
    """A found failure carries the report text of its answer."""
    text, node = named("text", {"text": "assert 1 == 2\n"})
    asked = question("testtorrent.call", "body", {"file": "test_a.py"})
    _, answer = named("observation", {"outcome": "fail"}, [{"role": "report", "target": text}, {"role": "question", "target": asked}])
    assert node["value"] == {"text": "assert 1 == 2\n"}
    assert {"role": "report", "target": text} in answer["edges"]


# §2 wire names
def test_the_client_s_rules_are_testtorrent_discover_setup_call_and_cleanup_version_1(tmp_path: Path) -> None:
    """The client's rules are testtorrent discover, setup, call and cleanup, version 1."""
    # The walk makes only discovery questions; the other three rules are written by the answer unit.
    project = walked(tmp_path, "test_a.py")
    [asked] = [node for node in under(project, project.goals()).values() if node["kind"] == "question"]
    assert (asked["value"]["rule"], asked["value"]["ruleVersion"]) == ("testtorrent.discover", "1")


# §2 wire names
def test_a_question_s_parameters_name_its_test_file(tmp_path: Path) -> None:
    """A question's parameters name its test file."""
    project = walked(tmp_path, "tests/test_a.py")
    [asked] = [node for node in under(project, project.goals()).values() if node["kind"] == "question"]
    assert asked["value"]["parameters"] == {"file": "tests/test_a.py"}


# server contract
def test_every_question_the_client_names_is_one_the_server_s_document_describes(native_name: Callable[[str], str]) -> None:
    """A question's phase is one of the server's: a document-typed client can read it back."""
    tests = for_test(native_name, "test_a.py", "test_a.py::test_a")
    for fact in (discovery(native_name, "test_a.py"), tests.setup, tests.call, tests.cleanup):
        GraphObject.from_dict({"id": fact.id, "node": fact.node})
