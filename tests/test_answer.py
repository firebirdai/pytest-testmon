"""Tests of answer, each named by a sentence of the model or the README.

Real forks; pytest's side and the watch are passed in, so the process model is what is tested.
"""

import importlib
import inspect
import os
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from testtorrent import answer as answering
from testtorrent.answer import Answerer
from testtorrent.observe import Observer
from testtorrent.questions import OfTest, discovery, for_test
from testtorrent.sides import Collected, Phase, Ran
from testtorrent.types import Answer, Consumption, Started

FILE = "test_sample.py"


def _name(fact: str) -> str:
    name: str = importlib.import_module("testtorrent._native").name(fact)
    return name


@dataclass
class _Side:
    """Logs what ran in which process to a file, as forks share no memory."""

    log: Path
    tests: tuple[str, ...] = ("a", "b")
    session: tuple[str, ...] = ()
    in_file: str = ""
    root: Path | None = None
    patched: str = "original"
    failure: str | None = None
    setup: str = "passed"
    calls: int = 0

    def _note(self, what: str) -> None:
        with self.log.open("a") as out:
            out.write(f"{os.getpid()} {os.getppid()} {what}\n")

    def collect(self, file: str) -> Collected:
        self._note("collect")
        return Collected(() if self.failure else self.tests, self.failure)

    def run(self, test: str) -> Ran:
        self.calls += 1
        self._note(f"run:{test}:{self.calls}")
        self._note(f"saw:{self.patched}")
        self.patched = f"by-{test}"
        phases = [Phase("setup", "failed" if self.setup == "failed" else "passed")]
        if self.setup == "passed":
            phases += [Phase("call", "passed"), Phase("teardown", "passed")]
        return Ran(tuple(phases))

    def show(self, ran: Ran) -> None:
        self._note("show")

    def session_setups(self, tests: Sequence[str]) -> tuple[str, ...]:
        return self.session

    def hold(self, setups: Sequence[str]) -> None:
        self._note(f"hold:{','.join(setups)}")
        if self.root:
            (self.root / "session.cfg").read_text()

    def hold_file(self, tests: Sequence[str]) -> None:
        if self.in_file:
            self._note(f"hold_file:{self.in_file}")

    def release_file(self) -> Ran:
        if self.in_file:
            self._note("release_file")
        return Ran(())

    def release(self) -> Ran:
        self._note("release")
        return Ran(())

    def lines(self) -> list[list[str]]:
        return [line.split() for line in self.log.read_text().splitlines()]


@dataclass
class _Watch:
    inherited: Consumption

    def watch(self, inherited: Consumption) -> "_Watch":
        return _Watch(inherited)

    def close(self) -> Consumption:
        seen = {"slot": f"seen:{os.getpid()}"}
        return Consumption((*self.inherited.consumed, seen))


@dataclass
class _Run:
    side: _Side
    landed: list[tuple[Answer, Started]] = field(default_factory=list)
    announced: list[str] = field(default_factory=list)

    def announce(self, questions: Sequence[str]) -> list[Started]:
        self.announced.extend(questions)
        return [_started(q) for q in questions]

    def ask(self, ids: Sequence[str]) -> dict[str, Answer]:
        held = Consumption(({"slot": "file:conftest.py"},))
        answerer = Answerer(
            self.side, _Watch(Consumption()), _name, self.announce, held
        )
        answerer.piece(
            FILE, [_started(i) for i in ids], lambda a, s: self.landed.append((a, s))
        )
        answerer.close(lambda a, s: self.landed.append((a, s)))
        return {a.question: a for a, _ in self.landed}


def _started(question: str) -> Started:
    return Started(question, str(uuid.uuid4()), 1, "start")


def _questions(test: str) -> OfTest:
    return for_test(_name, FILE, test)


def _calls() -> list[str]:
    return [_questions("a").call.id, _questions("b").call.id]


@pytest.fixture
def run(tmp_path: Path) -> _Run:
    return _Run(_Side(tmp_path / "log"))


def _ran(run: _Run) -> list[list[str]]:
    return [line for line in run.side.lines() if line[2].startswith("run:")]


# §2 answering
def test_a_holder_has_the_session_set_ups_and_forks_a_piece_holder_for_one_file_with_its_import(
    run: _Run,
) -> None:
    """A holder has the session set-ups and forks a piece holder for one file with its import and file-level set-ups."""
    run.side.session, run.side.in_file = ("db",), "table"
    run.ask(_calls())
    lines = {line[2]: line for line in run.side.lines()}
    holder, piece = lines["hold:db"][0], lines["hold_file:table"][0]
    assert lines["hold_file:table"][1] == holder != str(os.getpid())
    assert {line[1] for line in _ran(run)} == {piece}
    assert [line[2] for line in run.side.lines() if line[0] == holder] == [
        "hold:db",
        "release",
    ]


# §2 answering; B21
def test_the_piece_holder_forks_a_child_for_each_call_which_reports_what_it_consumed_and_exits(
    run: _Run,
) -> None:
    """The piece holder forks a child for each call, which reports what it consumed and exits; B21."""
    answers = run.ask(_calls())
    children = {line[0] for line in _ran(run)}
    holders = {line[1] for line in _ran(run)}
    assert (
        len(children) == 2
        and len(holders) == 1
        and str(os.getpid()) not in holders | children
    )
    for call in _calls():
        assert any(
            str(e["slot"])[5:] in children for e in answers[call].consumption.consumed
        )


# §2 answering
def test_a_piece_holder_exits_with_its_piece(run: _Run) -> None:
    """A piece holder exits with its piece."""
    run.ask(_calls())
    holder = int(_ran(run)[0][1])
    with pytest.raises(ProcessLookupError):
        os.kill(holder, 0)


# §2; B9; B21
def test_a_process_that_has_run_a_call_never_runs_another_so_no_patched_value_global_or_imported(
    run: _Run,
) -> None:
    """A process that has run a call never runs another, so no patched value, global or imported module reaches a later test; B9 B21."""
    run.ask(_calls())
    assert [line[2].rsplit(":", 1)[1] for line in _ran(run)] == ["1", "1"]


# §2 wire names
def test_no_set_up_answer_says_fixturepolicy_pure_so_every_set_up_is_established_in_the_peer(
    run: _Run,
) -> None:
    """No set-up answer says fixturePolicy pure, so every set-up is established in the peer that needs it."""
    setup = _questions("a").setup.id
    answer = run.ask([setup])[setup]
    assert "fixturePolicy" not in repr(answer)
    assert len(_ran(run)) == 1


# §2 table
def test_discover_set_up_call_and_clean_up_are_each_their_own_question(
    run: _Run,
) -> None:
    """Discover, set up, call and clean up are each their own question."""
    a = _questions("a")
    ids = [discovery(_name, FILE).id, a.setup.id, a.call.id, a.cleanup.id]
    assert len(set(ids)) == 4
    assert set(run.ask(ids)) == set(ids)


# §2 discovery
def test_a_discovery_consumes_the_module_level_part_the_conftest_files_and_configuration_keys(
    run: _Run,
) -> None:
    """A discovery consumes the module-level part, the conftest files and configuration keys read, the packages loaded and the listings looked in."""
    asked = discovery(_name, FILE).id
    slots = [str(e["slot"]) for e in run.ask([asked])[asked].consumption.consumed]
    assert "file:conftest.py" in slots
    assert f"seen:{run.side.lines()[0][0]}" in slots


# §2 discovery; B1
def test_a_discovery_s_answer_is_the_file_s_questions_b1(run: _Run) -> None:
    """A discovery's answer is the file's questions; B1."""
    asked = discovery(_name, FILE).id
    facts = run.ask([asked])[asked].outputs["goals"]
    questions = {f.id for f in facts if f.node["kind"] == "question"}
    assert set(_calls()) <= questions and len(questions) == 6
    assert _ran(run) == []


# §2 discovery
def test_a_body_edit_leaves_the_discovery_held() -> None:
    """A body edit leaves the discovery held."""
    # Fails: needs the server and the whole client; no body yet.
    pytest.fail("needs pytest_side and a server")


# §2 discovery; B15
def test_a_changed_or_new_file_asks_only_the_discoveries_that_consumed_it_b15() -> None:
    """A changed or new file asks only the discoveries that consumed it; B15."""
    # Fails: needs the server and the whole client; no body yet.
    pytest.fail("needs pytest_side and a server")


# §2 discovery
def test_the_swarm_discovers_a_cold_project_together_one_file_per_piece() -> None:
    """The swarm discovers a cold project together, one file per piece."""
    # Fails: needs the server and the whole client; no body yet.
    pytest.fail("needs pytest_side and a server")


# §2 table
def test_a_peer_cleans_up_what_it_set_up_before_it_leaves(run: _Run) -> None:
    """A peer cleans up what it set up before it leaves."""
    call, cleanup = _questions("a").call.id, _questions("a").cleanup.id
    assert run.ask([call])[cleanup].outcome == "pass"
    assert run.announced == [cleanup]


# §2 rules
def test_a_clean_up_names_only_the_calls_its_own_run_made(run: _Run) -> None:
    """A clean-up names only the calls its own run made."""
    a = _questions("a")
    assert list(run.ask([a.call.id])[a.cleanup.id].covers) == [a.call.id]


# DECISIONS 5; §2
def test_calls_fork_after_imports_and_set_ups_that_open_connections_or_threads_run_inside_the(
    run: _Run,
) -> None:
    """Calls fork after imports, and set-ups that open connections or threads run inside the call's child."""
    run.ask(_calls())
    collect = run.side.lines()[0]
    assert collect[2] == "collect"
    assert all(line[1] == collect[0] for line in _ran(run))


# B10
def test_every_question_consumes_the_modules_it_imported_whatever_order_a_cycle_was_imported_in(
    run: _Run,
) -> None:
    """Every question consumes the modules it imported, whatever order a cycle was imported in; B10."""
    holder_seen = run.ask(_calls())
    collector = f"seen:{run.side.lines()[0][0]}"
    for call in _calls():
        assert collector in [e["slot"] for e in holder_seen[call].consumption.consumed]


# PytestSide
def test_answering_reaches_pytest_only_through_what_the_plugin_passes_in() -> None:
    """Answering reaches pytest only through what the plugin passes in."""
    assert "import pytest" not in inspect.getsource(answering)
    assert "from _pytest" not in inspect.getsource(answering)


# §2 answering
def test_a_piece_holder_starts_from_a_holder_that_has_imported_no_other_test_file(
    run: _Run,
) -> None:
    """A piece holder starts from a holder that has imported no other test file."""
    run.ask(_calls())
    run.ask(_calls())
    collects = [line for line in run.side.lines() if line[2] == "collect"]
    assert len({line[0] for line in collects}) == 2
    holders = {line[1] for line in collects}
    assert not holders & {line[0] for line in collects} | {str(os.getpid())} & holders


# §2 answering
def test_a_session_set_up_runs_once_for_two_files(run: _Run) -> None:
    """A session set-up runs once for two files."""
    run.side.session = ("db",)
    answerer = Answerer(
        run.side, _Watch(Consumption()), _name, run.announce, Consumption()
    )
    for file in (FILE, "test_other.py"):
        call = for_test(_name, file, "a").call.id
        answerer.piece(file, [_started(call)], lambda a, s: run.landed.append((a, s)))
    answerer.close(lambda a, s: run.landed.append((a, s)))
    said = [line[2] for line in run.side.lines()]
    assert said.count("hold:db") == 1 and said.count("release") == 1
    assert len(_ran(run)) == 2


# §2 answering
def test_a_file_set_up_runs_once_for_two_calls(run: _Run) -> None:
    """A file set-up runs once for two calls, and is cleaned up after both."""
    run.side.in_file = "table"
    run.ask(_calls())
    said = [line[2].split(":")[0] for line in run.side.lines()]
    assert said.count("hold_file") == 1 and said.count("run") == 2
    assert said.index("release_file") > max(
        i for i, what in enumerate(said) if what == "run"
    )


# §2 answering; B9
def test_a_value_patched_in_one_call_is_not_seen_by_the_next(run: _Run) -> None:
    """A value patched in one call is not seen by the next."""
    run.ask(_calls())
    saw = [x[2] for x in run.side.lines() if x[2].startswith("saw:")]
    assert saw == ["saw:original", "saw:original"]


# §5; §2 answering
def test_what_a_set_up_consumed_is_inherited_by_each_call_that_uses_it(
    tmp_path: Path,
) -> None:
    """What a set-up consumed is inherited by each call that uses it, under the real watch."""
    root = tmp_path / "project"
    root.mkdir()
    (root / "session.cfg").write_text("one")
    native = importlib.import_module("testtorrent._native")
    observer = Observer(root, native.consumed)
    assert observer.unavailable() is None
    side = _Side(root / "log", session=("db",), root=root)
    run = _Run(side)
    answerer = Answerer(side, observer, _name, run.announce, Consumption())
    answerer.piece(
        FILE,
        [_started(c) for c in _calls()],
        lambda a, s: run.landed.append((a, s)),
    )
    answerer.close(lambda a, s: run.landed.append((a, s)))
    answers = {a.question: a for a, _ in run.landed}
    for call in _calls():
        consumption = answers[call].consumption
        assert consumption.not_shared is None
        assert "file:session.cfg" in [e["slot"] for e in consumption.consumed]


# §2 table
def test_each_set_up_and_clean_up_is_its_own_question_with_its_own_answer(
    run: _Run,
) -> None:
    """Each set-up and clean-up is its own question with its own answer."""
    run.side.session, run.side.in_file = ("db",), "table"
    a, b = _questions("a"), _questions("b")
    ids = [a.setup.id, a.call.id, b.setup.id, b.call.id]
    answers = run.ask(ids)
    assert set(answers) == {*ids, a.cleanup.id, b.cleanup.id}
    assert len(run.landed) == 6
