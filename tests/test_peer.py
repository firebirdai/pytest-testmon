"""Tests of peer, each named by a sentence of the model or the README."""

from collections.abc import Mapping, Sequence

from testtorrent.peer import Parts, Tools, run_peer
from testtorrent.types import (
    Answer,
    Counts,
    Fact,
    Heard,
    Land,
    Listed,
    Opened,
    Outcome,
    Page,
    Piece,
    Question,
    Receipt,
    Started,
)


class _Double:
    """Server and tools for replies a healthy server will not give (2-tests/README.md)."""

    def __init__(
        self,
        versions: Sequence[str] = ("1",),
        accepts: Sequence[bool] = (True,),
        behind: bool = False,
    ) -> None:
        self.versions, self.accepts, self.behind = list(versions), list(accepts), behind
        self.reads: list[int] = []
        self.followed: list[str] = []
        self.completions = 0
        self.released = False

    def run(self) -> Receipt:
        tools = Tools(self, self, self, self, self)
        return run_peer(Parts(self, "run", "root", "goals", lambda opened: tools))

    def open(self, run: str, root: str, goals: str) -> Opened:
        return Opened(run, root, goals, "00", "c0", 0, 0)

    def read(self, run: str, cursor: str | None, limit: int) -> Page:
        self.reads.append(limit)
        changed = limit == 1 and len(self.versions) > 1
        version = self.versions.pop(0) if changed else self.versions[0]
        first = self.behind and len(self.reads) == 1
        listed = (Listed("q", "runnable"),) if first else ()
        return Page(listed, version, f"c{len(self.reads)}")

    def want(self, run: str, ids: Sequence[str]) -> Mapping[str, Question]:
        return {}

    def fetch(self, run: str, ids: Sequence[str]) -> Mapping[str, Fact]:
        return {}

    def start(
        self, run: str, batch: int, items: Sequence[tuple[str, str]]
    ) -> Sequence[Started]:
        return []

    def complete(
        self,
        run: str,
        version: str,
        event_cursor: str,
        final_batch: int,
        outcome: Outcome,
    ) -> bool:
        self.completions += 1
        return self.accepts.pop(0)

    def release(self, run: str) -> None:
        self.released = True

    def follow(self, event_cursor: str) -> None:
        self.followed.append(event_cursor)

    def heard(self) -> Heard:
        return Heard(behind=self.behind)

    def choose(
        self, page: Page, facts: Mapping[str, Question], busy: object
    ) -> Piece | None:
        return None

    def announce(self, questions: Sequence[str]) -> list[Started]:
        return []

    def piece(self, file: str, started: Sequence[Started], land: Land) -> None:
        return None

    def close(self, land: Land) -> None:
        return None

    def answer(self, page: Page) -> list[Answer]:
        return []

    def land(self, answer: Answer, started: Started) -> None:
        return None

    def flush(self) -> None:
        return None

    def hear(self, answered: Mapping[str, str]) -> None:
        return None

    def counts(self) -> Counts:
        return Counts()


# §1.6
def test_a_peer_is_one_process_with_its_own_server_run_it_finds_picks_answers_reports_and_leaves() -> (
    None
):
    """A peer is one process with its own server run: it finds, picks, answers, reports and leaves."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §1.7
def test_peers_never_talk_to_each_other_and_meet_only_at_the_server() -> None:
    """Peers never talk to each other and meet only at the server."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §1.8
def test_a_peer_needs_no_earlier_peer_s_memory_or_disk_if_it_dies_nothing_it_reported_is_lost() -> (
    None
):
    """A peer needs no earlier peer's memory or disk; if it dies nothing it reported is lost and anyone may ask the rest."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §1.9
def test_duplicate_work_is_allowed_and_waiting_behind_another_peer_s_start_is_not() -> (
    None
):
    """Duplicate work is allowed and waiting behind another peer's start is not."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §1.10; §3; B17
def test_apart_from_the_ids_of_what_it_asked_nothing_a_peer_holds_grows_with_the_project() -> (
    None
):
    """Apart from the ids of what it asked, nothing a peer holds grows with the project."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_a_peer_holds_run_id_root_id_goals_id_digest_key_event_cursor_and_batch_numbers_constant() -> (
    None
):
    """A peer holds run id, root id, goals id, digest key, event cursor and batch numbers, constant in size."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_a_peer_holds_one_plan_page_and_the_question_facts_it_names_at_most_1_000() -> (
    None
):
    """A peer holds one plan page and the question facts it names, at most 1,000."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_imported_modules_and_set_ups_of_the_piece_are_held_per_file_and_gone_with_the_piece() -> (
    None
):
    """Imported modules and set-ups of the piece are held per file and gone with the piece."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_session_set_ups_held_are_only_those_its_own_calls_required() -> None:
    """Session set-ups held are only those its own calls required."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_consumed_names_are_held_only_for_the_question_in_hand() -> None:
    """Consumed names are held only for the question in hand."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_a_peer_keeps_the_id_of_each_question_it_asked_and_the_answer_id_of_each_call_awaiting() -> (
    None
):
    """A peer keeps the id of each question it asked and the answer id of each call awaiting clean-up."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_bind_answers_are_held_per_outside_name_the_plan_asks_for() -> None:
    """Bind answers are held per outside name the plan asks for."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 table
def test_counts_of_asked_shared_and_not_shared_by_reason_are_constant_in_size() -> None:
    """Counts of asked, shared and not shared by reason are constant in size."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 sentence; B19
def test_a_peer_holds_no_root_no_goals_list_no_whole_plan_no_index_of_tests_or_names_b19() -> (
    None
):
    """A peer holds no root, no goals list, no whole plan, no index of tests or names; B19."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §3 sentence
def test_a_peer_reads_the_files_it_imports_and_runs_and_never_hashes_a_file_it_did_not_consume() -> (
    None
):
    """A peer reads the files it imports and runs, and never hashes a file it did not consume."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table; B13
def test_no_page_is_read_twice_to_refresh_b13() -> None:
    """No page is read twice to refresh; B13."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table
def test_a_peer_reads_what_is_left_one_page_at_a_time_each_page_once() -> None:
    """A peer reads what is left one page at a time, each page once."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_a_feed_that_fell_behind_takes_a_new_event_cursor_from_a_page_of_one_and_goes_on() -> (
    None
):
    """A feed that fell behind takes a new event cursor from a page of one and goes on."""
    double = _Double(behind=True)
    double.run()
    assert double.reads[:2] == [1000, 1]
    assert double.followed == ["c1", "c2"]
    assert double.reads.count(1000) == 1


# §2 rules
def test_when_its_pages_are_used_up_and_questions_are_still_open_a_peer_reads_what_is_left_again() -> (
    None
):
    """When its pages are used up and questions are still open, a peer reads what is left again."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 table
def test_a_peer_leaves_by_cleaning_up_what_it_set_up_reporting_it_and_completing_the_run() -> (
    None
):
    """A peer leaves by cleaning up what it set up, reporting it and completing the run."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §4 verbs
def test_complete_is_1_request_repeated_only_if_a_peer_changed_the_plan_meanwhile() -> (
    None
):
    """Complete is 1 request, repeated only if a peer changed the plan meanwhile."""
    once = _Double()
    once.run()
    assert once.completions == 1
    changed = _Double(versions=("1", "2"), accepts=(False, True))
    assert changed.run().ended == "completed"
    assert changed.completions == 2


# §1.9; §2 table
def test_answers_stay_after_the_run_closes() -> None:
    """Answers stay after the run closes."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_a_clean_up_covers_only_the_calls_its_own_run_made() -> None:
    """A clean-up covers only the calls its own run made."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_if_a_peer_dies_before_cleaning_up_those_calls_are_open_again() -> None:
    """If a peer dies before cleaning up, those calls are open again."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_a_peer_asks_a_question_at_most_once() -> None:
    """A peer asks a question at most once."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_a_peer_leaves_when_every_question_still_open_is_one_it_asked() -> None:
    """A peer leaves when every question still open is one it asked."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 rules
def test_a_peer_releases_its_run_when_the_server_refuses_completion_because_questions_it_asked() -> (
    None
):
    """A peer releases its run when the server refuses completion because questions it asked are still open."""
    double = _Double(accepts=(False,))
    assert double.run().ended == "released"
    assert double.released
    assert double.completions == 1


# §2 wire names
def test_every_run_names_the_branch_as_its_kept_line_and_no_base() -> None:
    """Every run names the branch as its kept line and no base."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")


# §2 wire names
def test_a_run_s_environment_is_a_label_for_people_and_no_answer_depends_on_it() -> (
    None
):
    """A run's environment is a label for people and no answer depends on it."""
    # Failing: needs the real server and the other units
    raise NotImplementedError("not written")
