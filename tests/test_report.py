"""Tests of report, each named by a sentence of the model or the README."""

import json
import uuid
from collections.abc import Callable, Iterator

import pytest
from conftest import World

from testtorrent.report import Disagreement, Reporter
from testtorrent.types import Answer, Consumption, Outcome, Started
from testtorrent.wire.run import Runs

Opening = Callable[[int], World]


def watch(world: World) -> list[str]:
    paths: list[str] = []
    world.client.get_httpx_client().event_hooks["request"].append(
        lambda r: paths.append(r.url.path.rsplit("/", 2)[-2] if "observations" in r.url.path
                               else r.url.path.rsplit("/", 1)[-1])
    )
    return paths


def start(world: World, batch: int, question: str, run: str = "") -> Started:
    runs = Runs(world.client, "tests", "")
    (started,) = runs.start(run or world.run, batch, [(str(uuid.uuid4()), question)])
    return started


def answer(world: World, question: str, outcome: Outcome = "pass") -> Answer:
    consumed = ({"slot": world.slot, "digest": world.digest},)
    return Answer(question, outcome, Consumption(consumed))


def peer(world: World) -> str:
    run = str(uuid.uuid4())
    Runs(world.client, "tests", "").open(run, world.root, world.goals)
    return run


def reporter(world: World, run: str = "") -> Reporter:
    return Reporter(world.client, run or world.run, world.name)


# §2 table
def test_as_each_answer_lands_the_peer_ensures_its_facts_then_reports_it(
    open_world: Opening,
) -> None:
    """As each answer lands the peer ensures its facts, then reports it."""
    world = open_world(1)
    started = start(world, 1, world.questions[0])
    paths = watch(world)
    reporter(world).land(answer(world, started.question), started)
    assert paths == ["exchanges", "exchanges", "observations"]


# §2 table
def test_a_report_batches_only_what_is_already_waiting(open_world: Opening) -> None:
    """A report batches only what is already waiting."""
    world = open_world(2)
    mine = reporter(world)
    for batch, question in enumerate(world.questions, 1):
        mine.land(answer(world, question), start(world, batch, question))
        assert mine.counts().final_batch == batch


# §4 verbs
def test_ensure_then_report_happens_per_question_asked_only(open_world: Opening) -> None:
    """Ensure then report happens per question asked only."""
    world = open_world(3)
    mine = reporter(world)
    paths = watch(world)
    mine.flush()
    mine.hear({world.questions[1]: "0" * 64})
    assert paths == []


# §2 table
def test_in_endgame_the_highest_numbered_start_to_report_stands(open_world: Opening) -> None:
    """In endgame the highest-numbered start to report stands."""
    world = open_world(1)
    question, other = world.questions[0], peer(world)
    early = start(world, 1, question)
    late = start(world, 1, question, other)
    assert late.generation > early.generation
    reporter(world, other).land(answer(world, question, "fail"), late)
    mine = reporter(world)
    mine.land(answer(world, question), early)
    assert [d.standing for d in mine.disagreements] == ["fail"]


# §5 one rule; §6
def test_an_answer_that_is_not_shared_is_counted_with_its_reason(open_world: Opening) -> None:
    """An answer that is not shared is counted with its reason."""
    world = open_world(1)
    mine = reporter(world)
    question = world.questions[0]
    unshared = Answer(question, "pass", Consumption(not_shared="network"))
    mine.land(unshared, start(world, 1, question))
    counts = mine.counts()
    assert (counts.asked, counts.shared, counts.not_shared) == (1, 0, {"network": 1})


# §3 table
def test_calls_awaiting_clean_up_are_named_to_the_clean_up_that_covers_them(
    open_world: Opening,
) -> None:
    """Calls awaiting clean-up are named to the clean-up that covers them."""
    world = open_world(2)
    call, cleanup = world.questions
    mine = reporter(world)
    mine.land(answer(world, call), start(world, 1, call))
    sent: list[bytes] = []
    world.client.get_httpx_client().event_hooks["request"].append(lambda r: sent.append(r.read()))
    covering = Answer(cleanup, "pass", answer(world, cleanup).consumption, covers={call: ""})
    mine.land(covering, start(world, 2, cleanup))
    assert any(b'"purpose":"covers"' in body.replace(b" ", b"") for body in sent)


# §4 verbs
def test_completion_names_the_number_of_report_batches_the_server_holds(
    open_world: Opening,
) -> None:
    """Completion names the number of report batches the server holds."""
    world = open_world(1)
    mine = reporter(world)
    mine.land(answer(world, world.questions[0]), start(world, 1, world.questions[0]))
    runs = Runs(world.client, "tests", "")
    page = runs.read(world.run, None, 1)
    final = mine.counts().final_batch
    assert not runs.complete(world.run, page.version, page.event_cursor, final + 1, "pass")
    assert runs.complete(world.run, page.version, page.event_cursor, final, "pass")


# §5 one rule
@pytest.mark.parametrize("reason", ["network"])
def test_a_not_shared_answer_is_never_reported(open_world: Opening, reason: str) -> None:
    """A not shared answer is never reported."""
    world = open_world(1)
    question = world.questions[0]
    started = start(world, 1, question)
    paths = watch(world)
    reporter(world).land(Answer(question, "pass", Consumption(not_shared=reason)), started)
    assert paths == []


# §5; RULES 8
def test_an_answer_whose_consumption_was_not_fully_observed_is_never_shared(
    open_world: Opening,
) -> None:
    """An answer whose consumption was not fully observed is never shared."""
    world = open_world(1)
    question = world.questions[0]
    half = Consumption(({"slot": world.slot, "digest": world.digest},), "thread still alive")
    reporter(world).land(Answer(question, "pass", half), start(world, 1, question))
    later = Runs(world.client, "tests", "").read(peer(world), None, 10)
    assert [(x.question, x.state) for x in later.listed] == [(question, "runnable")]


# §6
def test_two_answers_to_one_question_under_the_same_consumed_facts_that_disagree_are_detected(
    open_world: Opening,
) -> None:
    """Two answers to one question under the same consumed facts that disagree are detected and reported."""
    world = open_world(1)
    question, other = world.questions[0], peer(world)
    early = start(world, 1, question)
    late = start(world, 1, question, other)
    reporter(world, other).land(answer(world, question), late)
    mine = reporter(world)
    mine.land(answer(world, question, "fail"), early)
    assert mine.disagreements == [Disagreement(question, "fail", "pass")]


# server contract: a node is a set of role and target pairs the server's store keeps
def test_no_fact_a_report_sends_names_one_target_under_two_roles(open_world: Opening) -> None:
    """No fact a report sends names one target under two roles."""
    world = open_world(1)
    started = start(world, 1, world.questions[0])
    sent: list[object] = []
    world.client.get_httpx_client().event_hooks["request"].append(
        lambda r: sent.append(json.loads(r.content or "null"))
    )
    reporter(world).land(answer(world, started.question), started)

    def targets(found: object) -> Iterator[list[str]]:
        if isinstance(found, dict):
            if isinstance(found.get("edges"), list):
                yield [edge["target"] for edge in found["edges"]]
            found = list(found.values())
        if isinstance(found, list):
            for each in found:
                yield from targets(each)

    each = list(targets(sent))
    assert any(each)
    assert all(len(edges) == len(set(edges)) for edges in each)
