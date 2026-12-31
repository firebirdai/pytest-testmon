"""The behaviours of ``features/xdist``, named by their sentences in docs/client.md."""

from testtorrent.features.xdist import Queue


class Controller:
    def __init__(self):
        self.answered = set()

    def __call__(self):
        return set(self.answered)


def test_a_peers_answer_for_a_test_still_in_the_controllers_queue_removes_it():
    peer = Controller()
    queue = Queue(["a", "b", "c"], peer)
    peer.answered = {"b"}

    assert [queue.take(), queue.take(), queue.take()] == ["a", "c", None]


def test_a_peers_answer_for_a_test_already_on_a_worker_changes_nothing():
    peer = Controller()
    queue = Queue(["a", "b"], peer)
    sent = queue.take()
    peer.answered = {sent}

    assert sent == "a"
    assert queue.take() == "b"


def test_no_worker_is_idle_while_an_open_test_is_unstarted(checkout):
    for number in range(4):
        checkout.write(
            f"test_{number}.py",
            f"def test_{number}():\n    record()\n\n\ndef test_more_{number}():\n    record()\n",
        )

    assert checkout.run("-n", "3") == (0, 8), checkout.output
    assert checkout.run("-n", "3") == (0, 0), checkout.output


def test_the_variables_the_runner_sets_for_its_workers_are_no_part_of_what_a_test_read(
    checkout,
):
    checkout.write(
        "test_env.py",
        """
        import os


        def test_env():
            record()
            os.environ.get("NOT_SET_ANYWHERE")
        """,
    )

    assert checkout.run("-n", "2") == (0, 1), checkout.output
    assert checkout.run() == (0, 0), checkout.output
