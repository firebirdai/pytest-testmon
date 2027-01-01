"""One queue in the controller; a test a peer answered never leaves it."""

from collections import deque


class Queue:
    def __init__(self, tests, answered):
        self.unsent = deque(tests)
        self.answered = answered

    def take(self):
        """The next test that is still open, or None."""
        done = self.answered()
        while self.unsent:
            test = self.unsent.popleft()
            if test not in done:
                return test
        return None


def scheduler(config, log, answered):
    """xdist's load scheduler, fed one open test at a time.

    ``answered`` returns the node ids peers have answered.
    """
    from xdist.scheduler.load import LoadScheduling

    class Shared(LoadScheduling):
        def schedule(self):
            if self.collection is None:
                if not self._check_nodes_have_same_collection():
                    return
                self.collection = next(iter(self.node2collection.values()))
                self.queue = Queue(self.collection, answered)
                self.indexes = {name: i for i, name in enumerate(self.collection)}
            for node in self.nodes:
                self.check_schedule(node)

        def check_schedule(self, node, duration=0):
            if node.shutting_down or self.collection is None:
                return
            # A worker starts a test only once it knows the one after it.
            while len(self.node2pending[node]) < 2:
                if (test := self.queue.take()) is None:
                    node.shutdown()
                    break
                self.node2pending[node].append(self.indexes[test])
                node.send_runtest_some([self.indexes[test]])
            self.pending = [self.indexes[t] for t in self.queue.unsent]

        @property
        def tests_finished(self):
            return (
                self.collection is not None
                and not self.queue.unsent
                and all(len(p) < 2 for p in self.node2pending.values())
            )

    return Shared(config, log)
