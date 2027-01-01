"""The controller holds the queue; a worker holds its running test and the next."""

from types import SimpleNamespace

import pytest
from xdist.remote import Producer

from testmon.scheduling.scheduler import GraphScheduler


class Worker:
    shutting_down = False

    def __init__(self):
        self.gateway = SimpleNamespace(id="worker")
        self.sent = []

    def send_runtest_some(self, indices):
        self.sent.extend(indices)

    def shutdown(self):
        self.shutting_down = True


def drive(dist, answered=(), arrive=()):
    """Run a suite of three files on two workers, one result at a time."""
    cases = [f"test_{name}.py::test_{number}" for name in "abc" for number in range(5)]
    values = {"tx": ["popen", "popen"], "maxschedchunk": None}
    config = SimpleNamespace(
        getvalue=values.get,
        option=SimpleNamespace(dist=dist, loadscopereorder=False),
    )
    known = set(answered)
    scheduler = GraphScheduler(
        config,
        Producer("test"),
        workers=2,
        admit=lambda asked: list(asked),
        answered=lambda case: case in known,
        ran_ahead=lambda _cases: None,
        settled=lambda _cases, _unsent: None,
        exhausted=lambda: None,
        preferred=lambda _collection, _waiting: 0,
        seed=1,
        fall_back=lambda: False,
        confirm=lambda: None,
    )
    workers = [Worker(), Worker()]
    for worker in workers:
        scheduler.add_node(worker)
        scheduler.add_node_collection(worker, cases)
    scheduler.schedule()
    ran, deepest, results = {worker: [] for worker in workers}, 0, 0
    while any(scheduler.node2pending.values()):
        for worker in workers:
            held = scheduler.node2pending[worker]
            deepest = max(deepest, len(held))
            # A worker starts its first test only once it has the next.
            if len(held) > 1 or (held and worker.shutting_down):
                ran[worker].append(cases[held[0]])
                if results == 0:
                    known.update(arrive)
                results += 1
                scheduler.mark_test_complete(worker, held[0])
    scheduler.close()
    return cases, list(ran.values()), deepest


@pytest.mark.parametrize("dist", ["load", "loadfile"])
def test_a_worker_never_holds_more_than_its_running_test_and_the_next(dist):
    cases, ran, deepest = drive(dist)

    assert deepest == 2
    assert sorted(ran[0] + ran[1]) == sorted(cases)


@pytest.mark.parametrize("dist", ["load", "loadfile"])
def test_a_test_answered_while_the_controller_holds_it_is_never_sent(dist):
    cases = [f"test_{name}.py::test_4" for name in "abc"]

    every, ran, _deepest = drive(dist, arrive=cases)

    assert sorted(ran[0] + ran[1]) == sorted(set(every) - set(cases))


def test_loadfile_keeps_each_file_on_one_worker_while_feeding_it():
    cases, ran, _deepest = drive("loadfile", arrive=["test_a.py::test_3"])

    files = [{case.partition("::")[0] for case in one} for one in ran]
    assert not files[0] & files[1]
