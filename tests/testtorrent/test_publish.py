"""The behaviours of ``features/publish``, named by their sentences in docs/client.md."""

import os

import json
import sys
import pytest
from tests.testtorrent.conftest import FLAGS
from tests.testtorrent.fake import FakeServer
from testtorrent.features.discover import declare_test
from testtorrent.features.publish import Publisher
from testtorrent.lib.graph import Node


def two_tests(checkout):
    checkout.write(
        "test_two.py",
        """
        def test_a():
            record()


        def test_b():
            record()
        """,
    )


def test_a_test_finishes_its_result_is_sent_and_the_worker_keeps_nothing_about_it():
    server, warned = FakeServer(), []
    publisher = Publisher(server, warned.append)
    declared = declare_test("test_two.py", "test_two.py::test_a")
    reads = Node.of("group", {"purpose": "dependencies", "count": 0})
    start = publisher.start([declared])[declared.id]

    publisher.finish(declared, start, reads, {}, "pass", {})

    ((observation, question),) = server.reported
    assert observation.value["outcome"] == "pass"
    assert observation.value["generation"] == start["generation"]
    assert question == Node.of("question", declared.value, [("reads", reads.id)]).id
    assert publisher.holding == []
    assert warned == []


def test_the_server_restarts_mid_run_the_same_numbered_batch_is_resent_and_the_run_completes(
    checkout,
):
    two_tests(checkout)
    checkout.service.failures["observations"] = 2

    assert checkout.run() == (0, 2), checkout.output

    assert "not shared" not in checkout.output
    assert checkout.run() == (0, 0), checkout.output


def test_the_server_is_down_for_the_whole_run_every_test_runs_failures_are_shown_and_the_run_says_it_was_not_shared(
    checkout,
):
    checkout.write("test_bad.py", "def test_bad():\n    record()\n    assert 0\n")
    two_tests(checkout)
    checkout.service.close()

    assert checkout.run() == (1, 3), checkout.output

    assert "not shared" in checkout.output
    assert "test_bad" in checkout.output


def test_only_a_question_the_plan_lists_is_started_and_any_other_test_runs_unshared(
    checkout,
):
    # An ignored file is no part of the run's input, so the discovery is refused.
    checkout.write(".gitignore", "__pycache__/\nlocal.txt\n")
    checkout.write("local.txt", "mine\n")
    checkout.write(
        "test_local.py",
        """
        from pathlib import Path

        VALUE = Path("local.txt").read_text()


        def test_local():
            record()
        """,
    )

    assert checkout.run() == (0, 1), checkout.output
    assert "404" not in checkout.output, checkout.output
    assert checkout.run() == (0, 1), checkout.output


def test_the_client_sends_its_project_key_in_the_x_api_key_header(checkout):
    two_tests(checkout)

    assert checkout.run() == (0, 2), checkout.output

    assert checkout.service.seen
    assert {key for _, _, key, _ in checkout.service.seen} == {
        os.environ["TESTTORRENT_API_KEY"]
    }
    assert checkout.run() == (0, 0), checkout.output


def test_a_finished_run_is_completed_on_the_server_naming_the_plan_version_it_saw(
    checkout,
):
    two_tests(checkout)

    assert checkout.run() == (0, 2), checkout.output

    ended = [
        status
        for _, path, status in checkout.service.answered
        if path.endswith("/completion")
    ]
    assert ended == [201], ended


def test_just_before_a_test_runs_the_peer_looks_at_what_the_feed_has_delivered_and_a_test_answered_by_then_is_not_run(
    checkout,
):
    other = [sys.executable, "-m", "pytest", *FLAGS, "test_late.py::test_second"]
    checkout.write(
        "test_late.py",
        f"""
        import subprocess
        import time


        def test_first():
            record()
            subprocess.run({other!r}, check=True)
            time.sleep(2)  # the feed delivers the answer meanwhile


        def test_second():
            record()
        """,
    )

    assert checkout.run() == (0, 2), checkout.output

    assert "1 passed, 1 skipped" in checkout.output
    reserved = [
        item
        for _, path, _, body in checkout.service.seen
        if "attempts" in path
        for item in (body if isinstance(body, dict) else json.loads(body))["items"]
    ]
    # the discovery and test_first here, test_second in the other run, not again
    assert len(reserved) == 3, reserved


@pytest.mark.parametrize("url", ["", "not-a-url"])
def test_with_no_server_address_or_one_that_cannot_be_used_every_test_runs(
    checkout, url
):
    checkout.write("pytest.ini", f"[pytest]\ntesttorrent_url = {url}\n")
    checkout.write("test_one.py", "def test_one():\n    record()\n")

    assert checkout.run() == (0, 1), checkout.output
    assert "not shared" in checkout.output


def test_the_server_address_comes_from_testtorrent_url(checkout, monkeypatch):
    checkout.write("pytest.ini", "[pytest]\n")
    checkout.write("test_one.py", "def test_one():\n    record()\n")
    monkeypatch.setenv("TESTTORRENT_URL", checkout.service.url)

    assert checkout.run() == (0, 1), checkout.output
    assert checkout.run() == (0, 0), checkout.output


def test_only_an_answer_the_plan_calls_satisfied_is_skipped_a_failure_runs_again(
    checkout,
):
    checkout.write("test_bad.py", "def test_bad():\n    record()\n    assert False\n")
    assert checkout.run() == (1, 1), checkout.output

    assert checkout.run() == (1, 1), checkout.output
