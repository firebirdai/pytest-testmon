"""Tests of pick, each named by a sentence of the model or the README."""

import random
from collections.abc import Collection

from testtorrent.pick import Pick, still_to_ask
from testtorrent.types import Listed, Page, Piece, Question, Started


def _question(id: str, file: str) -> Question:
    return Question(id, "testtorrent.call", "call", {"file": file})


FACTS = {i: _question(i, f) for i, f in (("a1", "a"), ("a2", "a"), ("b1", "b"))}


class _NoServer:
    """`choose` asks the server nothing."""

    def __getattr__(self, name: str) -> None:
        raise AssertionError(name)


def _choose(
    busy: Collection[str] = (), answered: Collection[str] = (), seed: int = 0
) -> Piece | None:
    listed = tuple(Listed(i, "runnable", "x" if i in answered else None) for i in FACTS)
    pick = Pick(_NoServer(), "run", random.Random(seed))  # pyright: ignore[reportArgumentType]
    return pick.choose(Page(listed, "1", "c"), FACTS, busy)


def _ids(piece: Piece | None) -> set[str]:
    assert piece is not None
    return {q.id for q in piece.questions}


# §2 piece
def test_a_piece_is_the_open_questions_of_one_test_file_they_share_an_import() -> None:
    """A piece is the open questions of one test file; they share an import."""
    for seed in range(10):
        piece = _choose(seed=seed)
        assert piece is not None
        assert _ids(piece) == {
            i for i, q in FACTS.items() if q.parameters["file"] == piece.file
        }


# §2 table
def test_a_peer_takes_a_random_file_nobody_is_on_and_finishes_it_before_taking_another() -> (
    None
):
    """A peer takes a random file nobody is on and finishes it before taking another."""
    assert {frozenset(_ids(_choose(seed=s))) for s in range(30)} == {
        frozenset({"a1", "a2"}),
        frozenset({"b1"}),
    }
    assert all(_ids(_choose(busy={"a1"}, seed=s)) == {"b1"} for s in range(30))


# §2 table
def test_a_peer_wants_the_question_facts_of_the_piece_it_picks() -> None:
    """A peer wants the question facts of the piece it picks."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table
def test_a_peer_starts_the_piece_s_questions_to_tell_peers() -> None:
    """A peer starts the piece's questions to tell peers."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table; B14
def test_a_start_answered_already_answered_drops_the_question_unless_the_plan_still_lists_it() -> (
    None
):
    """A start answered already answered drops the question unless the plan still lists it open; B14."""
    listed = {"u": Listed("u", "runnable", "answer"), "n": Listed("n", "runnable")}
    started = [Started(q, q, 1, "already answered") for q in ("u", "n")]
    assert [s.question for s in still_to_ask(started, listed)] == ["u"]


# §2 rules
def test_a_call_that_has_an_answer_no_clean_up_covers_is_still_open_and_is_asked_last() -> (
    None
):
    """A call that has an answer no clean-up covers is still open and is asked last."""
    assert all(
        _ids(_choose(answered={"b1"}, seed=s)) == {"a1", "a2"} for s in range(30)
    )
    assert _ids(_choose(answered=set(FACTS))) <= set(FACTS)


# §2 rules
def test_haves_are_hints_and_the_start_is_the_check_a_missed_have_costs_at_most_a_duplicate_start() -> (
    None
):
    """Haves are hints and the start is the check: a missed have costs at most a duplicate start."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table
def test_when_every_open_question_has_been_started_a_peer_starts_one_anyway() -> None:
    """When every open question has been started, a peer starts one anyway."""
    assert _ids(_choose(busy=set(FACTS)))


# §4 verbs
def test_start_happens_only_per_question_asked() -> None:
    """Start happens only per question asked."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 piece
def test_a_peer_works_the_open_questions_of_a_file_on_its_page_or_those_a_discovery_it_just() -> (
    None
):
    """A peer works the open questions of a file on its page, or those a discovery it just answered found."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")
