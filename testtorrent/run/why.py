"""--testtorrent-why <test id>: what a test consumed, and who answered it.

From README.md, "Use it":

> When `--testtorrent-why` is given the id of an answered test, pytest prints the test's question, every dependency it consumed with its name and digest, one per line, and who answered it.
"""

from testtorrent.swarm.session import Session
from testtorrent.swarm.store import Store


def why(session: Session, store: Store, test: str) -> list[str]:
    """Give the lines that show a test's question, dependencies and who answered it."""
    raise NotImplementedError
