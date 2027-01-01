"""Tests of ensure, each named by a sentence of the model or the README."""

import hashlib
import importlib
import subprocess
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from conftest import World, graph

from testtorrent.ensure import Walk, ensure, ensure_root, exchange, ignored
from testtorrent.types import Fact, Opened
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.run import Runs

type Step = Callable[[], tuple[Opened, int]]


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project of its own content, so its root is new to the server."""
    subprocess.run(["git", "init", "-q", tmp_path], check=True)
    (tmp_path / ".gitignore").write_text(".env\n")
    (tmp_path / ".env").write_text("SECRET=1\n")
    for number in range(3):
        (tmp_path / f"test_{number}.py").write_text(f"# {uuid.uuid4()}\ndef test_it(): ...\n")
    return tmp_path


@pytest.fixture
def step(client: AuthenticatedClient, project: Path) -> Step:
    """The ensure step and the number of exchanges it took."""

    def run() -> tuple[Opened, int]:
        sent: list[str] = []
        hooks = client.get_httpx_client().event_hooks["request"]
        hooks.append(lambda r: sent.append(r.url.path))
        native = importlib.import_module("testtorrent._native")
        opened = ensure_root(
            client,
            project,
            "tests",
            test_files=sorted(p.name for p in project.glob("test_*.py")),
            keep="",
            project=native.Project,
        )
        hooks.pop()
        return opened, sum(path.endswith("/exchanges") for path in sent)

    return run


def walked(project: Path) -> Walk:
    native = importlib.import_module("testtorrent._native")
    files = "\n".join(sorted(p.name for p in project.glob("test_*.py")))
    return native.Project(str(project), files, ignored(project))


def lacking(client: AuthenticatedClient, run: str, ids: Sequence[str]) -> list[str]:
    return exchange(client, run, ids=ids).need


# §1.2
def test_the_client_ensures_facts_only_missing_ones_travel(
    open_world: Callable[[int], World], native_name: Callable[[str], str]
) -> None:
    """The client ensures facts: only missing ones travel."""
    world = open_world(1)
    facts: list[Fact] = graph(native_name, 1)[0]
    first = ensure(world.client, world.run, facts)
    again = ensure(world.client, world.run, facts)
    assert (first.new, again.new, again.held) == (len(facts), 0, len(facts))


# §2 table
def test_the_ensure_step_asks_about_the_root_id_walks_down_only_under_missing_ids_and_sends(
    step: Step, project: Path
) -> None:
    """The ensure step asks about the root id, walks down only under missing ids and sends missing facts children first."""
    first, _ = step()
    (project / "test_0.py").write_text(f"# {uuid.uuid4()}\n")
    second, _ = step()
    assert first.root != second.root
    assert 0 < second.new < first.new


# §1 not peers
def test_the_ensure_step_runs_once_for_each_copy_of_the_project_before_any_peer_ensures_the_root(
    step: Step, client: AuthenticatedClient
) -> None:
    """The ensure step runs once for each copy of the project, before any peer, ensures the root and goals, and exits."""
    opened, _ = step()
    assert lacking(client, opened.run, [opened.root, opened.goals]) == []


# §1 not peers
def test_the_ensure_step_is_the_only_part_that_reads_the_whole_project() -> None:
    """The ensure step is the only part that reads the whole project."""
    package = Path(__file__).parents[1] / "testtorrent"
    walkers = {p.name for p in package.glob("*.py") if "_native.Project" in p.read_text()}
    assert walkers <= {"_native.pyi", "ensure.py", "plugin.py", "pytest_side.py"}


# §2 discovery
def test_the_goals_are_one_discovery_question_per_test_file(
    step: Step, client: AuthenticatedClient
) -> None:
    """The goals are one discovery question per test file."""
    opened, _ = step()
    runs = Runs(client, "tests", "")
    listed = [x.question for x in runs.read(opened.run, None, 1000).listed]
    questions = runs.want(opened.run, listed).values()
    assert sorted(str(q.parameters["file"]) for q in questions) == [
        "test_0.py",
        "test_1.py",
        "test_2.py",
    ]


# §1; B17
def test_the_ensure_step_reads_the_project_streaming_and_keeps_no_file_contents_b17(
    project: Path,
) -> None:
    """The ensure step reads the project streaming and keeps no file contents; B17."""
    walk = walked(project)
    sent = walk.facts(walk.children(walk.root()))
    assert "def test_it" not in sent


# §4 verbs
def test_ensure_costs_1_request_if_nothing_changed_and_about_4_if_one_file_did(
    step: Step, project: Path
) -> None:
    """Ensure costs 1 request if nothing changed and about 4 if one file did."""
    step()
    _, unchanged = step()
    (project / "test_0.py").write_text(f"# {uuid.uuid4()}\n")
    _, changed = step()
    assert unchanged == 0  # the open reply is the one request
    assert 1 <= changed <= 6


# §6 output
def test_a_second_run_prints_every_fact_of_the_root_and_goals_as_held(step: Step) -> None:
    """A second run prints every fact of the root and goals as held."""
    first, _ = step()
    second, _ = step()
    assert (second.held, second.new) == (first.held + first.new, 0)
    assert second.held > 2


# §6 output
def test_the_ensure_step_counts_new_facts_from_what_the_server_added(
    step: Step, client: AuthenticatedClient
) -> None:
    """The ensure step counts new facts from what the server added."""
    sent: list[int] = []
    client.get_httpx_client().event_hooks["request"].append(
        lambda r: sent.append(r.read().count(b'"node"'))
    )
    opened, _ = step()
    assert opened.new == sum(sent) > 0


# §2 table
def test_the_ensure_step_opens_its_own_run_with_the_root_and_goals_ids_and_sends_what_that_run(
    step: Step, project: Path
) -> None:
    """The ensure step opens its own run with the root and goals ids and sends what that run lacks."""
    first, _ = step()
    second, _ = step()
    walk = walked(project)
    assert (first.root, first.goals) == (walk.root(), walk.goals())
    assert first.run != second.run
    assert second.new == 0


# §2 wire names
def test_the_root_leaves_git_out_and_marks_what_version_control_ignores_as_withheld(
    project: Path,
) -> None:
    """The root leaves .git out and marks what version control ignores as withheld."""
    walk = walked(project)
    sent = walk.facts(walk.children(walk.root()))
    assert "file:.git" not in sent.replace("file:.gitignore", "")
    assert '"presence":"withheld","slot":"file:.env"' in sent
    assert hashlib.sha256(b"SECRET=1\n").hexdigest() not in sent
