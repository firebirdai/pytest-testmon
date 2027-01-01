"""What a person sees of "the conversation".

From conversation.md, "The conversation":

> A run and the server have three exchanges, and no others: pin, ask and work.
"""

import shutil
import uuid

import pytest
from tests.conftest import Project
from tests.support_c import Gate, Proxy, background, fails_when, numbers

from tests.conftest import Project
from tests.support_a import passes
from tests.support_integrator import refusing_one


def test_when_the_same_change_is_made_to_one_file_in_a_directory_of_ten_files_and_in_a_directory_of_a_thousand_files_each_on_a_warm_server_and_with_the_same_tests_using_that_file_the_two_last_lines_count_the_same_number_of_nodes_sent(project: Project) -> None:
    """When the same change is made to one file in a directory of ten files and in a directory of a thousand files, each on a warm server and with the same tests using that file, the two last lines count the same number of nodes sent."""
    sent = []
    for size in (10, 1000):
        made = Project(project.path.parent / f"of{size}", project.server, uuid.uuid4().hex)
        made.path.mkdir()
        made.write("pytest.ini", "[pytest]\n")
        for number in range(size):
            made.write(f"prices/{number}.txt", f"{made.marker} {number}")
        made.write("test_tax.py", project.noting("test_vat", "assert open('prices/0.txt').read()"))
        passes(made)
        made.write("prices/0.txt", f"{made.marker} changed")
        sent.append(numbers(passes(made))["nodes"])
    assert sent[0] == sent[1] > 0, sent


def test_when_a_suite_grows_tenfold_and_reads_no_new_outside_name_the_last_line_counts_as_many_bound_names_as_before(project: Project) -> None:
    """When a suite grows tenfold and reads no new outside name, the last line counts as many bound names as before."""
    project.write("pytest.ini", "[pytest]\ntesttorrent_exclude = local.txt\n")
    project.write("local.txt", "x")
    read = "assert open('local.txt').read() == 'x'"
    bound = []
    for size in (1, 10):
        project.write("test_many.py", "".join(project.noting(f"test_{n}", read) for n in range(size)))
        assert project.pytest().code == 0
        bound.append(numbers(project.pytest())["bound"])
    assert bound == [1, 1]


def test_when_the_earlier_root_given_as_a_hint_is_wrong_the_run_still_reports_the_same_answers(project: Project) -> None:
    """When the earlier root given as a hint is wrong, the run still reports the same answers."""
    project.write("test_tax.py", project.noting("test_vat"))
    assert project.pytest().code == 0
    unrelated = Project(project.path.parent / "unrelated", project.server, project.marker)
    unrelated.path.mkdir()
    unrelated.write("pytest.ini", "[pytest]\n")
    unrelated.write("test_rate.py", project.noting("test_rate"))
    assert unrelated.pytest().code == 0
    (project.path / "test_tax.py").unlink()
    shutil.copy(unrelated.path / "test_rate.py", project.path / "test_rate.py")
    ran = project.pytest()
    assert ran.code == 0
    assert "1 answered earlier" in ran.output
    assert project.ran == ["test_vat", "test_rate"]


def test_when_a_test_reads_an_environment_name_that_no_earlier_run_saw_the_run_binds_it_and_counts_it_in_the_last_line(project: Project) -> None:
    """When a test reads an environment name that no earlier run saw, the run binds it and counts it in the last line."""
    project.write("test_env.py", project.noting("test_currency"))
    assert numbers(project.pytest())["bound"] == 0
    name = f"CURRENCY_{project.marker}"
    project.write("test_env.py", project.noting("test_currency", f"import os\n    assert os.environ.get('{name}') is None"))
    ran = project.pytest()
    assert ran.code == 0
    assert numbers(ran)["bound"] == 1


def test_when_the_reply_to_a_sent_batch_is_lost_the_run_sends_the_batch_again_and_ends_with_the_same_report_as_a_run_that_lost_nothing(project: Project, proxy: Proxy) -> None:
    """When the reply to a sent batch is lost, the run sends the batch again and ends with the same report as a run that lost nothing."""
    text = project.noting("test_vat") + project.noting("test_rate", "assert 0, 'wrong rate'")
    project.write("test_tax.py", text)
    other = Project(project.path.parent / "other", project.server, uuid.uuid4().hex)
    other.path.mkdir()
    other.write("pytest.ini", "[pytest]\n")
    other.write("test_tax.py", text)
    nothing_lost = other.pytest()
    for batch in ("/attempts/1$", "/observations/1$"):
        proxy.lose_reply("PUT", batch)
    ran = project.pytest(TESTTORRENT_URL=proxy.url)
    assert proxy.lost == 2
    assert ran.code == nothing_lost.code == 1
    assert "1 failed, 1 passed" in ran.output and "1 failed, 1 passed" in nothing_lost.output
    assert "not shared" not in ran.output and "refused" not in ran.output
    again = project.pytest()
    assert "1 answered earlier" in again.output and "1 failed (answered earlier)" in again.output


def test_when_a_peer_starts_a_test_and_then_stalls_another_peer_runs_that_test_without_waiting_for_it(project: Project) -> None:
    """When a peer starts a test and then stalls, another peer runs that test without waiting for it."""
    gate = Gate.beside(project)
    project.write("test_slow.py", gate.test(project, "test_slow"))
    first = background(project)
    gate.reached()
    ran = project.copy("other").pytest()
    assert ran.code == 0
    assert "1 passed" in ran.output
    assert not first.done()
    gate.open()
    assert first.result().code == 0
    assert project.ran == ["test_slow", "test_slow"]


def test_when_the_server_no_longer_holds_the_run_s_feed_cursor_the_run_reads_the_plan_again_and_finishes_with_every_test_answered(project: Project, proxy: Proxy) -> None:
    """When the server no longer holds the run's feed cursor, the run reads the plan again and finishes with every test answered."""
    gate = Gate.beside(project)
    project.write("test_a.py", gate.test(project, "test_stall"))
    project.write("test_many.py", "".join(project.noting(f"test_{n}") for n in range(150)))
    first = background(project, TESTTORRENT_URL=proxy.url)
    gate.reached()
    proxy.cut("/events")
    assert project.copy("other").pytest().code == 0
    proxy.restore()
    gate.open()
    ran = first.result()
    assert ran.code == 0, ran.output
    assert 410 in proxy.statuses("/events")
    assert "150 answered earlier" in ran.output
    assert sorted(project.ran) == sorted(["test_stall", "test_stall", *(f"test_{n}" for n in range(150))])


def test_when_a_peer_changes_a_result_just_before_the_run_completes_the_run_reads_what_changed_and_its_report_shows_that_result(project: Project) -> None:
    """When a peer changes a result just before the run completes, the run reads what changed and its report shows that result."""
    gate = Gate.beside(project)
    vat, flag = fails_when(project, "test_vat")
    project.write("test_a.py", vat)
    project.write("test_b.py", gate.test(project, "test_stall"))
    first = background(project)
    gate.reached()
    flag.touch()
    assert project.copy("other").pytest("--testtorrent-again", "-k", "vat").code == 1
    gate.open()
    ran = first.result()
    assert ran.code == 1, ran.output
    assert "1 failed (answered earlier)" in ran.output
    assert "wrong rate" in ran.output


def test_when_the_server_refuses_one_batch_the_run_s_later_answers_are_still_shared(project: Project) -> None:
    """When the server refuses one batch, the run's later answers are still shared."""
    for name in ("a", "b"):
        project.write(f"{name}.txt", "one\n")
        project.write(f"test_{name}.py", project.noting(f"test_{name}", f"open({name + '.txt'!r}).read()"))
    passes(project)
    for name in ("a", "b"):
        project.write(f"{name}.txt", "two\n")
    with refusing_one(project.server.url, "/attempts/") as relay:
        refused = project.pytest(TESTTORRENT_URL=relay)
    assert "the server refused: 500" in refused.output, refused.output
    passes(project)
    assert project.ran.count("test_a") + project.ran.count("test_b") == 5, project.ran


def test_a_test_is_answered_when_its_test_pytest_question_is_satisfied_a_plan_lists_the_questions_still_to_run(project: Project) -> None:
    """A test is answered when its `test.pytest` question is satisfied; a plan lists the questions still to run."""
    project.write("test_tax.py", project.noting("test_vat") + project.noting("test_rate"))
    passes(project)
    assert project.ran == ["test_vat", "test_rate"]
    assert "2 answered earlier" in passes(project).output
    assert project.ran == ["test_vat", "test_rate"]
