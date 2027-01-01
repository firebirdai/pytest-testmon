"""Tests of wire, each named by a sentence of the model or the README."""

import filecmp
import os
import subprocess
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from conftest import Served, World

import testtorrent.wire
from testtorrent.ensure import Refused, connect, exchange, open_as
from testtorrent.feed import Events
from testtorrent.report import Reporter
from testtorrent.types import Answer, Consumption, Page, Started
from testtorrent.wire import AuthenticatedClient
from testtorrent.wire.run import Runs


def runs(world: World) -> Runs:
    return Runs(world.client, "tests", "")


def plan(world: World) -> Page:
    return runs(world).read(world.run, None, 1000)


def start(world: World, batch: int, questions: tuple[str, ...]) -> Sequence[Started]:
    return runs(world).start(world.run, batch, [(str(uuid.uuid4()), q) for q in questions])


def passed(world: World, question: str) -> Answer:
    consumed = ({"slot": world.slot, "digest": world.digest},)
    return Answer(question, "pass", Consumption(consumed))


def complete(world: World, final_batch: int) -> bool:
    seen = plan(world)
    return runs(world).complete(world.run, seen.version, seen.event_cursor, final_batch, "pass")


# §2 table
def test_each_peer_opens_its_own_run_with_the_root_and_goals_ids(
    open_world: Callable[[int], World],
) -> None:
    """Each peer opens its own run with the root and goals ids."""
    world = open_world(1)
    peer = str(uuid.uuid4())
    receipt = open_as(world.client, peer, world.root, world.goals, "tests", "")
    assert (str(receipt.run), receipt.input_) == (peer, world.root)
    assert receipt.state.value == "active"


# §2 table
def test_the_ensure_step_asks_about_ids_and_sends_missing_facts_by_one_exchange(
    open_world: Callable[[int], World],
) -> None:
    """The ensure step asks about ids, and sends missing facts, by one exchange."""
    world = open_world(1)
    absent = world.fact("text", {"text": str(uuid.uuid4())}, {})
    receipt = exchange(world.client, world.run, ids=[world.root, absent.id])
    assert receipt.need == [absent.id]
    assert exchange(world.client, world.run, objects=[absent]).need == []
    assert exchange(world.client, world.run, ids=[absent.id]).need == []


# §2 table
def test_a_peer_reads_what_is_left_from_the_plan(open_world: Callable[[int], World]) -> None:
    """A peer reads what is left from the plan."""
    world = open_world(2)
    assert {x.question for x in plan(world).listed} == set(world.questions)


# §2 table
def test_a_peer_hears_what_peers_answer_from_the_run_s_events(
    open_world: Callable[[int], World],
) -> None:
    """A peer hears what peers answer from the run's events."""
    world = open_world(2)
    feed = Events(world.client, world.run, plan(world).event_cursor)
    question = world.questions[0]
    (started,) = start(world, 1, (question,))
    Reporter(world.client, world.run, world.name).land(passed(world, question), started)
    assert question in feed.heard().answered


# §2 table
def test_a_peer_tells_the_server_which_questions_it_starts(
    open_world: Callable[[int], World],
) -> None:
    """A peer tells the server which questions it starts."""
    world = open_world(1)
    (started,) = start(world, 1, world.questions)
    assert (started.disposition, started.generation > 0) == ("start", True)


# §2 table
def test_a_peer_reports_each_answer_in_a_numbered_batch(
    open_world: Callable[[int], World],
) -> None:
    """A peer reports each answer in a numbered batch."""
    world = open_world(2)
    reporter = Reporter(world.client, world.run, world.name)
    for started in start(world, 1, world.questions):
        reporter.land(passed(world, started.question), started)
    assert (reporter.counts().final_batch, reporter.counts().shared) == (2, 2)


# §2 table
def test_a_peer_completes_the_run_when_nothing_required_is_left(
    open_world: Callable[[int], World],
) -> None:
    """A peer completes the run when nothing required is left."""
    world = open_world(1)
    reporter = Reporter(world.client, world.run, world.name)
    (started,) = start(world, 1, world.questions)
    reporter.land(passed(world, started.question), started)
    assert complete(world, 1)


# server contract
def test_a_run_that_will_not_finish_is_released_and_the_answers_already_given_stay(
    open_world: Callable[[int], World],
) -> None:
    """A run that will not finish is released and the answers already given stay."""
    world = open_world(2)
    first, second = world.questions
    (started,) = start(world, 1, (first,))
    Reporter(world.client, world.run, world.name).land(passed(world, first), started)
    runs(world).release(world.run)
    later = str(uuid.uuid4())
    open_as(world.client, later, world.root, world.goals, "tests", "")
    left = plan(World(**{**vars(world), "run": later}))
    assert [x.question for x in left.listed] == [second]


# README
def test_a_refusal_by_the_server_is_printed_with_its_type_and_detail(
    client: AuthenticatedClient,
) -> None:
    """A refusal by the server is printed with its type and detail."""
    with pytest.raises(Refused) as refused:
        exchange(client, str(uuid.uuid4()), ids=["0" * 64])
    assert refused.value.kind.startswith("urn:testmon:problem:")
    assert refused.value.kind in str(refused.value)
    assert refused.value.detail in str(refused.value)


# README
def test_every_request_carries_the_project_key(server: Served) -> None:
    """Every request carries the project key."""
    client = connect(server.url, server.key)
    keys: list[str | None] = []
    client.get_httpx_client().event_hooks["request"].append(
        lambda request: keys.append(request.headers.get("X-API-Key"))
    )
    run = str(uuid.uuid4())
    open_as(client, run, "0" * 64, "1" * 64, "tests", "")
    exchange(client, run, ids=["0" * 64])
    Events(client, run, "0").heard()
    assert keys == [server.key] * 3


# RULES 9
def test_the_wire_code_is_generated_from_the_server_s_api_document_and_never_edited_by_hand(
    tmp_path: Path,
) -> None:
    """The wire code is generated from the server's API document and never edited by hand."""
    committed = Path(__file__).parents[1] / "testtorrent" / "wire"
    document = os.environ["TESTTORRENT_DOCUMENT"]
    subprocess.run([committed / "generate.sh", document, tmp_path], check=True)
    assert testtorrent.wire.__file__
    left = {p.relative_to(committed) for p in committed.rglob("*.py") if p.name != "run.py"}
    assert left == {p.relative_to(tmp_path) for p in tmp_path.rglob("*.py")}
    assert all(filecmp.cmp(committed / p, tmp_path / p, shallow=False) for p in left)


# §2 table
def test_a_peer_reads_each_page_once_from_a_random_place_among_the_files(
    open_world: Callable[[int], World],
) -> None:
    """A peer reads what is left from a random place among the files, the same for every page."""
    world = open_world(2)
    sent: list[str | None] = []
    world.client.get_httpx_client().event_hooks["request"].append(
        lambda r: sent.append(r.url.params.get("start"))
    )
    mine = runs(world)
    first = mine.read(world.run, None, 1)
    second = mine.read(world.run, first.next_cursor, 1)
    runs(world).read(world.run, None, 1)
    assert {x.question for x in (*first.listed, *second.listed)} == set(world.questions)
    assert sent[0] == sent[1] != sent[2]
    assert sent[0]
