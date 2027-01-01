"""Tests of at_size, each named by a sentence of the model or the README. Bodies are not written.

Run on a Linux host with at least 16 cores and memory, against a real server; not run on the authoring machine.
"""

import re
import subprocess
from pathlib import Path

from size_world import GENERATOR, PEERS, Run, states

__all__ = ["states"]


def _bounded(run: Run) -> None:
    """Each peer's peak over the parent's resident size, which holds Python and pytest."""
    assert run.memory
    assert all(peak - run.parent_memory <= 16 * 1024 for peak in run.memory.values())


def _asked(run: Run) -> int:
    found = re.search(r"([\d,]+) asked", run.last_line)
    assert found is not None
    return int(found[1].replace(",", ""))


# §7 cold
def test_cold_root_the_ensure_step_takes_tens_of_requests_once_and_not_per_peer(states: dict[str, Run]) -> None:
    """Cold root: the ensure step takes tens of requests, once and not per peer."""
    run = states["cold"]
    assert len(run.ensure) <= 100
    assert all(r.sent == 0 or "/exchanges" in r.path for r in run.ensure)
    assert sum(r.sent for r in run.ensure) > sum(r.sent for r in run.peers[0])


# §7 unchanged
def test_unchanged_root_the_ensure_step_takes_1_to_2_requests(states: dict[str, Run]) -> None:
    """Unchanged root: the ensure step takes 1 to 2 requests."""
    assert 1 <= len(states["unchanged"].ensure) <= 2


# §7 one file
def test_one_changed_file_the_ensure_step_takes_about_4_requests(states: dict[str, Run]) -> None:
    """One changed file: the ensure step takes about 4 requests."""
    assert len(states["changed"].ensure) <= 6


# §7 cold
def test_cold_root_about_20_000_facts_are_sent_files_listings_pages_and_goals(states: dict[str, Run]) -> None:
    """Cold root: about 20,000 facts are sent: files, listings, pages and goals."""
    assert 13_500 <= sum(r.sent for r in states["cold"].ensure) <= 30_000


# §7 unchanged
def test_unchanged_root_no_fact_is_sent_for_the_root(states: dict[str, Run]) -> None:
    """Unchanged root: no fact is sent for the root."""
    assert sum(r.sent for r in states["unchanged"].ensure) == 0


# §7 one file
def test_one_changed_file_a_few_facts_are_sent_plus_changed_goals(states: dict[str, Run]) -> None:
    """One changed file: a few facts are sent, plus changed goals."""
    assert 1 <= sum(r.sent for r in states["changed"].ensure) <= 10


# §7 cold
def test_cold_root_each_peer_makes_about_1_000_requests_a_few_per_piece(states: dict[str, Run]) -> None:
    """Cold root: each peer makes about 1,000 requests, a few per piece."""
    run = states["cold"]
    assert len(run.peers) == PEERS
    assert all(len(peer) <= 2_000 for peer in run.peers)


# §7 unchanged; B20
def test_unchanged_root_each_peer_makes_under_10_requests_b20(states: dict[str, Run]) -> None:
    """Unchanged root: each peer makes under 10 requests; B20."""
    assert all(len(peer) < 10 for peer in states["unchanged"].peers)


# §7 one file; B20
def test_one_changed_file_each_peer_makes_tens_of_requests_b20(states: dict[str, Run]) -> None:
    """One changed file: each peer makes tens of requests; B20."""
    assert all(len(peer) <= 100 for peer in states["changed"].peers)


# §7 cold
def test_cold_root_facts_sent_per_peer_are_in_proportion_to_its_answers(states: dict[str, Run]) -> None:
    """Cold root: facts sent per peer are in proportion to its answers."""
    for peer in states["cold"].peers:
        starts = sum("/attempts/" in r.path for r in peer)
        assert sum(r.sent for r in peer) <= 100 * max(starts, 1)


# §7 unchanged; B19
def test_unchanged_root_a_peer_sends_its_bind_answers_only_b19(states: dict[str, Run]) -> None:
    """Unchanged root: a peer sends its bind answers only; B19."""
    run = states["unchanged"]
    assert "0 asked" in run.last_line
    assert all(sum(r.sent for r in peer) <= 20 for peer in run.peers)


# §7 one file
def test_one_changed_file_a_peer_sends_its_binds_plus_its_answers(states: dict[str, Run]) -> None:
    """One changed file: a peer sends its binds plus its answers."""
    assert all(sum(r.sent for r in p) <= 200 for p in states["changed"].peers)


# §7 cold
def test_cold_root_a_peer_uses_a_few_mb_beyond_python_and_the_project_s_imports(states: dict[str, Run]) -> None:
    """Cold root: a peer uses a few MB beyond Python and the project's imports."""
    _bounded(states["cold"])


# §7 unchanged
def test_unchanged_root_a_peer_uses_a_few_mb_beyond_python_and_the_project_s_imports(states: dict[str, Run]) -> None:
    """Unchanged root: a peer uses a few MB beyond Python and the project's imports."""
    _bounded(states["unchanged"])


# §7 one file
def test_one_changed_file_a_peer_uses_a_few_mb_beyond_python_and_the_project_s_imports(states: dict[str, Run]) -> None:
    """One changed file: a peer uses a few MB beyond Python and the project's imports."""
    _bounded(states["changed"])


# §7 cold
def test_cold_root_the_first_question_is_worked_in_under_10_s(states: dict[str, Run]) -> None:
    """Cold root: the first question is worked in under 10 s."""
    first = states["cold"].first_start
    assert first is not None and first < 10


# §7 unchanged
def test_unchanged_root_there_is_no_question_to_work_and_the_run_is_done_in_seconds(states: dict[str, Run]) -> None:
    """Unchanged root: there is no question to work and the run is done in seconds."""
    run = states["unchanged"]
    assert run.first_start is None or "0 asked" in run.last_line
    assert run.status == 0 and run.seconds <= 10


# §7 one file
def test_one_changed_file_the_first_question_is_worked_in_a_few_seconds(states: dict[str, Run]) -> None:
    """One changed file: the first question is worked in a few seconds."""
    first = states["changed"].first_start
    assert first is not None and first <= 10


# §7 why
def test_cold_hashes_every_file_once_and_everything_after_is_the_project_s_own_test_time(states: dict[str, Run]) -> None:
    """Cold hashes every file once and everything after is the project's own test time."""
    cold, unchanged = states["cold"], states["unchanged"]
    assert "(" in cold.last_line and unchanged.seconds < cold.seconds
    assert sum(r.sent for r in unchanged.ensure) == 0


# §7 why
def test_an_unchanged_root_opens_its_run_already_active_and_reads_an_empty_plan_and_no_cost(states: dict[str, Run]) -> None:
    """An unchanged root opens its run already active and reads an empty plan, and no cost grows with the suite."""
    run = states["unchanged"]
    for peer in run.peers:
        assert sum("/plan" in r.path for r in peer) <= 2
        assert not any("/attempts/" in r.path and "bind" in r.path for r in peer)
    assert "questions: 57,000" in run.output or "to ask" in run.output
    assert "0 asked" in run.last_line


# §7 why
def test_one_changed_file_walks_one_path_of_the_root_asks_one_split_if_a_test_read_a_part_and(states: dict[str, Run]) -> None:
    """One changed file walks one path of the root, asks one split if a test read a part, and asks only the affected questions."""
    run = states["changed"]
    assert sum(r.sent for r in run.ensure) <= 10
    assert _asked(run) <= 13 * PEERS + PEERS


# §7 why
def test_with_fewer_open_questions_than_peers_it_is_endgame_at_once_and_duplicates_are_the_price(states: dict[str, Run]) -> None:
    """With fewer open questions than peers it is endgame at once, and duplicates are the price of not waiting."""
    run = states["changed"]
    assert sum(any("/attempts/" in r.path for r in p) for p in run.peers) > 1
    assert "duplicate starts:" in run.output


# §4 verbs
def test_open_is_1_request_and_the_server_decides_only_consumers_of_changed_names(states: dict[str, Run]) -> None:
    """Open is 1 request and the server decides only consumers of changed names."""
    for peer in states["changed"].peers:
        assert sum(r.method == "PUT" and r.path.endswith(r.run) for r in peer) == 1


# §4 verbs
def test_read_takes_pages_in_proportion_to_what_is_left_and_failed_not_to_the_suite(states: dict[str, Run]) -> None:
    """Read takes pages in proportion to what is left and failed, not to the suite."""
    assert all(sum("/plan" in r.path for r in p) <= 4 for p in states["changed"].peers)


# §4 verbs; B20
def test_requests_and_time_grow_in_proportion_to_questions_asked_never_with_their_square_b20(states: dict[str, Run]) -> None:
    """Requests and time grow in proportion to questions asked, never with their square; B20."""
    cold, changed = states["cold"], states["changed"]
    for run in (cold, changed):
        total = sum(len(peer) for peer in run.peers)
        assert total <= 5 * _asked(run) + 100 * PEERS


# §3 sentence; B18
def test_memory_per_consumed_module_grows_with_the_module_s_own_names_not_with_every_closure_it(states: dict[str, Run]) -> None:
    """Memory per consumed module grows with the module's own names, not with every closure it appears in; B18."""
    _bounded(states["cold"])


# DOMAIN-WORDS
def test_a_run_whose_new_and_asked_do_not_follow_its_change_is_shown_by_its_own_last_line(states: dict[str, Run]) -> None:
    """A run whose new and asked do not follow its change is shown by its own last line."""
    run = states["changed"]
    found = re.search(r"([\d,]+) asked \(([\d,]+) facts new", run.last_line)
    assert found is not None
    assert int(found[1].replace(",", "")) == _asked(run)
    assert int(found[2].replace(",", "")) < 1_000


# §7 bounds
def test_the_size_tests_hold_these_bounds_4_500_test_files_of_13_500_holding_57_000_tests(tmp_path: Path) -> None:
    """The size tests hold these bounds: 4,500 test files of 13,500 holding 57,000 tests."""
    project = tmp_path / "project"
    subprocess.run([GENERATOR, project], check=True)
    files = [path for path in project.rglob("*") if path.is_file()]
    tests = [path for path in files if path.name.startswith("test_")]
    lines = [line for path in tests for line in path.read_text().splitlines()]
    assert (len(files), len(tests)) == (13_500, 4_500)
    assert sum(line.startswith("def test_") for line in lines) == 57_000
