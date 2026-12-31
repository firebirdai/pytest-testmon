"""What the scheduler hands to workers, without a service or real workers."""

from threading import Event, Timer
from types import SimpleNamespace

from testmon.scheduling import scheduler as graph_scheduler
from testmon.scheduling.scheduler import GraphScheduler

CASES = [f"test_a.py::test_{number}" for number in range(400)]


class Config:
    option = SimpleNamespace(dist="load", loadscopereorder=True)

    def getvalue(self, _name):
        return ["popen", "popen"]


class Node:
    def __init__(self):
        self.gateway = SimpleNamespace(id="gw")
        self.stolen = []
        self.sent = []
        self.shutting_down = False

    def send_runtest_some(self, indices):
        self.sent.extend(indices)

    def send_steal(self, indices):
        self.stolen = list(indices)

    def shutdown(self):
        self.shutting_down = True


def scheduler(answered=lambda _case: False, *, workers=2, admit=list, ahead=None):
    nodes = [Node() for _ in range(workers)]
    result = GraphScheduler(
        Config(),
        None,
        workers=workers,
        admit=admit,
        answered=answered,
        ran_ahead=(ahead if ahead is not None else []).extend,
        settled=lambda _cases: None,
        exhausted=lambda: None,
        preferred=lambda _collection, _waiting: 0,
        seed=0,
        fall_back=lambda: False,
        confirm=lambda: None,
    )
    for node in nodes:
        result.add_node(node)
        result.node2collection[node] = CASES
    result.schedule()
    return result, nodes


def finish(result, node):
    result.mark_test_complete(node, result.node2pending[node][0])


def test_a_worker_is_handed_a_short_queue_and_the_rest_stays_droppable():
    answered = set()
    result, nodes = scheduler(answered.__contains__)
    assert [len(node.sent) for node in nodes] == [graph_scheduler.QUEUE] * 2

    answered.update(CASES[100:300])
    while any(result.node2pending.values()):
        for node in nodes:
            if result.node2pending[node]:
                finish(result, node)
    result.close()

    ran = sorted(index for node in nodes for index in node.sent)
    assert ran == [*range(100), *range(300, 400)]


def test_workers_start_while_later_leases_are_still_outstanding():
    release, leased = Event(), []

    def admit(cases):
        if leased:
            release.wait(timeout=5)
        leased.append(len(cases))
        return list(cases)

    result, nodes = scheduler(admit=admit)

    assert all(node.sent for node in nodes)
    assert len(leased) == 1
    release.set()
    result.close()


def test_no_worker_is_idle_while_another_holds_work_it_has_not_started():
    """Sixteen workers, with the slow tests all handed to the first of them."""
    result, nodes = scheduler(workers=16)
    slow = set(result.node2pending[nodes[0]])
    left = {}
    finished = 0

    def runnable(node):
        # An xdist worker runs a test once it knows the next one, or is told to stop.
        queued = result.node2pending[node]
        return len(queued) >= 2 or bool(queued and node.shutting_down)

    while finished < len(CASES):
        for node in [node for node in nodes if runnable(node)]:
            index = result.node2pending[node][0]
            left.setdefault(node, 20 if index in slow else 1)
            left[node] -= 1
            if not left[node]:
                del left[node]
                finished += 1
                result.mark_test_complete(node, index)
        while thief_waits := [node for node in nodes if node.stolen]:
            node = thief_waits[0]
            indices, node.stolen = node.stolen, []
            result.remove_pending_tests_from_node(node, indices)
        if not all(runnable(node) for node in nodes):
            assert not result.waiting and not result.pending
            assert max(len(queued) for queued in result.node2pending.values()) <= 2
    result.close()


def test_leases_that_grant_one_test_each_do_not_leave_workers_waiting(monkeypatch):
    # Peers answered all but one test of every window.
    monkeypatch.setattr(graph_scheduler, "WINDOW", 4)
    monkeypatch.setattr(graph_scheduler, "HORIZON", 8)
    result, nodes = scheduler(admit=lambda cases: list(cases)[:1])

    while any(result.node2pending.values()):
        # An xdist worker runs a test once it knows the next one, or is told to stop.
        runnable = [
            node
            for node in nodes
            if len(result.node2pending[node]) >= 2
            or (result.node2pending[node] and node.shutting_down)
        ]
        assert runnable, "every worker is waiting to hear what follows"
        finish(result, runnable[0])
    result.close()

    assert sorted(index for node in nodes for index in node.sent) == [*range(0, 400, 4)]


def slow_leases(receipts):
    """The first lease answers at once; the rest wait until the test releases them."""
    release, leased = Event(), []

    def admit(cases):
        if leased:
            release.wait(timeout=5)
        leased.append(len(cases))
        return receipts(cases)

    return release, leased, admit


def drain(result, nodes, turns):
    for _ in range(turns):
        for node in nodes:
            if result.node2pending[node]:
                finish(result, node)


def test_workers_run_ahead_of_leases_that_have_only_granted():
    ahead = []
    release, leased, admit = slow_leases(list)
    result, nodes = scheduler(admit=admit, ahead=ahead)

    drain(result, nodes, 150)

    assert len(leased) == 1
    assert ahead
    assert all(len(result.node2pending[node]) > 1 for node in nodes)
    release.set()
    result.close()


def test_workers_wait_for_leases_once_one_reports_an_answer():
    ahead = []
    release, leased, admit = slow_leases(lambda cases: list(cases)[1:])
    result, nodes = scheduler(admit=admit, ahead=ahead)
    release.set()

    drain(result, nodes, 250)
    result.close()

    assert ahead == []
    ran = sorted(index for node in nodes for index in node.sent)
    assert len(ran) == len(CASES) - len(leased)


def test_no_more_than_ahead_tests_wait_for_a_receipt(monkeypatch):
    monkeypatch.setattr(graph_scheduler, "AHEAD", 128)
    release, leased, admit = slow_leases(list)
    ahead, at_release = [], []
    result, nodes = scheduler(admit=admit, ahead=ahead)

    def answer():
        at_release.append(len(ahead))
        release.set()

    timer = Timer(0.3, answer)
    timer.start()

    drain(result, nodes, 150)
    timer.join()

    # 300 tests finished: 128 leased, 128 ahead, then the service had to answer.
    assert at_release == [128]
    result.close()
