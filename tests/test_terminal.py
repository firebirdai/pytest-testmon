"""Tests of terminal, each named by a sentence of the model or the README. Bodies are not written."""

import re

from session import Fake
from session import run as _run

from testtorrent import terminal


# §6 output; B23
def test_the_first_line_says_root_13_496_facts_held_4_new_b23() -> None:
    """The first line says `root: 13,496 facts held, 4 new`; B23."""
    assert terminal.root(13_496, 4) == "root: 13,496 facts held, 4 new"


# §6 output; B23
def test_the_second_line_says_questions_56_990_found_10_to_ask_b23() -> None:
    """The second line says `questions: 56,990 found, 10 to ask`; B23."""
    assert terminal.questions(56_990, 10) == "questions: 56,990 found, 10 to ask"


# §6 bullets
def test_a_found_failure_is_printed_with_the_report_text_of_its_answer() -> None:
    """A found failure is printed with the report text of its answer."""
    line = terminal.found_failure("tests/test_plan.py::test_open", "assert 1 == 2")
    head = "FAILED tests/test_plan.py::test_open  (found: failed under this root)"
    assert line == f"{head}\nassert 1 == 2"


# §6 output
def test_the_not_shared_line_gives_the_count_by_reason_not_shared_3_2_network_1_subprocess() -> None:
    """The not shared line gives the count by reason: `not shared: 3 (2 network, 1 subprocess environment)`."""
    line = terminal.not_shared({"subprocess environment": 1, "network": 2})
    assert line == "not shared: 3 (2 network, 1 subprocess environment)"


# §6 bullets
def test_duplicate_starts_are_shown_when_there_are_any() -> None:
    """Duplicate starts are shown when there are any."""
    assert "duplicate starts: 2" in _run(Fake(duplicates=2))[1]
    assert not any("duplicate" in line for line in _run(Fake())[1])


# §6 output; B23
def test_the_last_line_is_n_found_m_asked_k_facts_new_of_t_b23() -> None:
    """The last line is `N found, M asked (K facts new of T)`; B23."""
    line = terminal.last(56_990, 10, 31, 13_531)
    assert line == "56,990 found, 10 asked (31 facts new of 13,531)"


# §6 bullets
def test_a_failure_names_the_peer_the_question_and_the_reason() -> None:
    """A failure names the peer, the question and the reason."""
    line = terminal.failure(3, "q1", "report refused")
    assert line == "ERROR peer 3, question q1: report refused"


# §5; README
def test_a_run_without_a_file_trace_says_it_asks_every_question() -> None:
    """A run without a file trace says it asks every question."""
    status, lines = _run(Fake(trace=False))
    assert status is None
    assert "every question is asked" in lines[0]


# §1 not peers; §3
def test_the_parent_holds_the_peers_exit_codes_and_counts_constant_in_size() -> None:
    """The parent holds the peers' exit codes and counts, constant in size."""
    small, large = _run(Fake(asked=1))[1], _run(Fake(asked=10_000))[1]
    assert len(small) == len(large)


# DOMAIN-WORDS; B22
def test_every_count_shows_held_against_new_or_found_against_asked_in_the_domain_s_words_only_b22() -> None:
    """Every count shows held against new or found against asked, in the domain's words only; B22."""
    text = "\n".join(_run(Fake(asked=2, duplicates=1))[1]).lower()
    assert "held" in text and "new" in text and "found" in text and "asked" in text
    for word in ("cache", "hit", "miss", "skip", "upload", "saved", "passed"):
        assert not re.search(rf"\b{word}\b", text)


# DOMAIN-WORDS; B22
def test_facts_are_ensured_and_answered_with_held_and_new_b22() -> None:
    """Facts are ensured and answered with held and new; B22."""
    lines = _run(Fake(asked=1, new=2))[1]
    assert lines[0] == "root: 96 facts held, 4 new"
    assert lines[-1].endswith("(6 facts new of 102)")
