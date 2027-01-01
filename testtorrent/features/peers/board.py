"""What the server says about each test file: answered, started by a peer, or open.

Holds in memory: the plan of the launcher's run, each listed file's questions
and the unexpired starts.
"""

from testtorrent.lib.feed import Starts
from testtorrent.lib.wire import Unavailable, View


class Board:
    """The queue every launcher shares, read through this launcher's own run."""

    def __init__(self, view: View, name):
        self.view = view
        self.name = name
        self.starts = Starts()

    def answered(self) -> set[str]:
        self.view.refresh()
        return self.view.answered()

    def questions(self, files: list[str]) -> dict[str, tuple[set[str], set[str]]]:
        """For each file, every question a peer may start, and those still open."""
        try:
            self.starts.read(self.view.server.follow(self.starts.cursor))
        except Unavailable:
            pass  # The plan's ``active`` still says who started what.
        result = {}
        for file in files:
            top = self.view.tops[name := self.name(file)]
            listed = self.view.listed.get(name, {})
            bodies = {node.id for node in listed.values()}
            still = {
                node.id for node in listed.values() if not self.view.satisfied(node)
            }
            result[file] = ({top.id} | bodies, still if listed else {top.id})
        return result

    def start(self, questions: set[str]) -> None:
        """Tell the other peers what this one is about to run."""
        self.view.server.start(sorted(questions))

    def under_way(self, questions: set[str]) -> bool:
        return any(
            self.starts.started(q) or self.view.fragments.get(q, {}).get("active")
            for q in questions
        )

    def close(self) -> None:
        self.view.server.cancel()
