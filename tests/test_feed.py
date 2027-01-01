"""Tests of feed, each named by a sentence of the model or the README."""

import uuid
from collections.abc import Callable

from conftest import World

from testtorrent.feed import Events
from testtorrent.report import Reporter
from testtorrent.types import Answer, Consumption, Heard
from testtorrent.wire.run import Runs


def follow(world: World) -> Events:
    page = Runs(world.client, "tests", "").read(world.run, None, 1)
    return Events(world.client, world.run, page.event_cursor)


def answer(world: World, run: str, question: str) -> None:
    (started,) = Runs(world.client, "tests", "").start(run, 1, [(str(uuid.uuid4()), question)])
    consumed = ({"slot": world.slot, "digest": world.digest},)
    reporter = Reporter(world.client, run, world.name)
    reporter.land(Answer(question, "pass", Consumption(consumed)), started)


def peer(world: World) -> str:
    run = str(uuid.uuid4())
    Runs(world.client, "tests", "").open(run, world.root, world.goals)
    return run


# §2 table
def test_a_peer_drops_answered_questions_from_the_page_and_piece_in_hand_when_it_hears_them(
    open_world: Callable[[int], World],
) -> None:
    """A peer drops answered questions from the page and piece in hand when it hears them."""
    world = open_world(2)
    feed = follow(world)
    answer(world, peer(world), world.questions[0])
    assert set(feed.heard().answered) == {world.questions[0]}


# §4 verbs
def test_hearing_is_one_stream_and_nothing_arrives_when_nothing_is_answered(
    open_world: Callable[[int], World],
) -> None:
    """Hearing is one stream and nothing arrives when nothing is answered."""
    feed = follow(open_world(1))
    assert (feed.heard(), feed.heard()) == (Heard(), Heard())


# §2 rules
def test_a_feed_that_fell_behind_is_not_a_reason_to_read_the_plan_again(
    open_world: Callable[[int], World],
) -> None:
    """A feed that fell behind is not a reason to read the plan again."""
    # Failing: 300 separate reports drive Fluree past 3.9 GiB (docs/server.md, Memory); only run 410 was InvalidObservation.
    world = open_world(300)
    feed = follow(world)
    other = peer(world)
    runs = Runs(world.client, "tests", "")
    consumed = ({"slot": world.slot, "digest": world.digest},)
    reporter = Reporter(world.client, other, world.name)
    items = [(str(uuid.uuid4()), q) for q in world.questions]
    for started in runs.start(other, 1, items):
        reporter.land(Answer(started.question, "pass", Consumption(consumed)), started)
    paths: list[str] = []
    world.client.get_httpx_client().event_hooks["request"].append(
        lambda r: paths.append(r.url.path)
    )
    assert feed.heard().behind
    assert not any(path.endswith("/plan") for path in paths)


# §2 table
def test_a_peer_hears_which_questions_peers_have_started(
    open_world: Callable[[int], World],
) -> None:
    """A peer hears which questions peers have started."""
    # Failing: the start hint had not arrived within the feed's 0.2 s quiet window.
    world = open_world(2)
    feed = follow(world)
    items = [(str(uuid.uuid4()), world.questions[1])]
    Runs(world.client, "tests", "").start(peer(world), 1, items)
    assert feed.heard().started == {world.questions[1]}


# server contract
def test_the_feed_ends_when_the_run_completes_or_is_released(
    open_world: Callable[[int], World],
) -> None:
    """The feed ends when the run completes or is released."""
    world = open_world(1)
    feed = follow(world)
    Runs(world.client, "tests", "").release(world.run)
    assert feed.heard().ended
