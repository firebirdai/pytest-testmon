"""Tests of parent, each named by a sentence of the model or the README. An empty body fails."""

from dataclasses import replace
from pathlib import Path

from session import Fake
from session import run as _run

from testtorrent.parent import Standing, Trouble
from testtorrent.settings import cores, read


# §1 not peers
def test_the_parent_starts_the_peers_waits_for_them_and_prints() -> None:
    """The parent starts the peers, waits for them and prints."""
    status, lines = _run(Fake(asked=1), peers=3)
    assert status == 0
    assert lines[-1].startswith("7 found, 3 asked")


# §1.7
def test_16_peers_on_one_machine_and_16_on_16_machines_are_the_same_swarm() -> None:
    """16 peers on one machine and 16 on 16 machines are the same swarm."""
    together = _run(Fake(asked=1, total=32), peers=16)[1]
    apart = [_run(Fake(asked=1, total=32), peers=1)[1] for _ in range(16)]
    assert together[-1].startswith("16 found, 16 asked")
    assert all(lines[-1].startswith("31 found, 1 asked") for lines in apart)


# §6 bullets
def test_a_found_failure_fails_the_invocation() -> None:
    """A found failure fails the invocation."""
    status, lines = _run(Fake(failures=(("t.py::test_a", "boom"),)))
    assert status == 1
    assert any(line.startswith("FAILED t.py::test_a") for line in lines)


# §6 bullets; B1
def test_found_is_all_questions_minus_those_this_invocation_asked_b1() -> None:
    """Found is all questions minus those this invocation asked; B1."""
    assert _run(Fake(asked=2, total=10), peers=2)[1][-1].startswith("6 found, 4 asked")


# §6; B29
def test_the_invocation_fails_if_a_peer_exits_without_a_completion_or_release_receipt_b29() -> None:
    """The invocation fails if a peer exits without a completion or release receipt; B29."""
    status, lines = _run(Fake(dies=True))
    assert status == 1
    assert "ERROR peer 1: exited 3 without a completion or release receipt" in lines


# §6 bullets
def test_the_invocation_fails_if_a_report_was_refused() -> None:
    """The invocation fails if a report was refused."""
    status, lines = _run(Fake(troubles=(Trouble("q1", "report refused: 422"),)))
    assert status == 1
    assert "ERROR peer 1, question q1: report refused: 422" in lines


# §6 bullets; B27
def test_the_invocation_fails_if_asked_does_not_equal_shared_plus_not_shared_with_reasons_b27() -> None:
    """The invocation fails if asked does not equal shared plus not shared with reasons; B27."""
    status, lines = _run(Fake(asked=2, shared=1))
    assert status == 1
    assert "ERROR peer 1: asked 2, shared 1, not shared 0" in lines


# §6 bullets
def test_a_peer_cannot_share_nothing_quietly() -> None:
    """A peer cannot share nothing quietly."""
    status, lines = _run(Fake(asked=5, shared=0))
    assert status == 1
    assert any("shared 0" in line for line in lines)


# DECISIONS 8; §6
def test_a_duplicate_that_fails_while_the_standing_answer_passes_fails_the_invocation_and_is() -> None:
    """A duplicate that fails while the standing answer passes fails the invocation and is named a disagreement."""
    trouble = Trouble("q1", "disagreement: duplicate failed, standing answer passes")
    status, lines = _run(Fake(troubles=(trouble,)))
    assert status == 1
    assert any("q1: disagreement" in line for line in lines)


# §6; RULES 8
def test_a_test_that_did_not_run_is_never_reported_as_passed() -> None:
    """A test that did not run is never reported as passed."""
    text = "\n".join(_run(Fake(asked=0))[1])
    assert "passed" not in text
    assert "10 found, 0 asked" in text


# §2 table; server contract
def test_the_run_the_ensure_step_opened_is_released_when_the_invocation_ends() -> None:
    """The run the ensure step opened is released when the invocation ends."""
    for fake in (Fake(), Fake(dies=True), Fake(broken=True)):
        _run(fake)
        assert fake.released == ["ensure-run"]


# §1
def test_the_parent_starts_one_peer_for_each_processor_core() -> None:
    """The parent starts one peer for each processor core."""
    env = {"TESTTORRENT_URL": "http://server", "TESTTORRENT_API_KEY": "key"}
    peers = read(env, Path.cwd()).peers
    assert peers == cores() >= 1
    assert _run(Fake(asked=1, total=10_000), peers=peers)[1][-1].split()[2] == f"{peers}"


# §6; run D
def test_a_question_two_peers_of_one_invocation_asked_is_a_duplicate_start() -> None:
    """A question two peers of one invocation asked is a duplicate start."""
    fake = Fake(asked=1)
    fake.left = replace(fake.left, ids=frozenset({"q1"}))
    assert "duplicate starts: 2" in _run(fake, peers=3)[1]


# §6; run A
def test_a_question_a_dead_peer_never_answered_is_not_printed_as_found() -> None:
    """A question a dead peer never answered is not printed as found."""
    fake = Fake(dies=True)
    fake.standing = lambda opened: Standing(0, 4)
    assert _run(fake)[1][-1].startswith("0 found, 0 asked")
