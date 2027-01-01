"""What the terminal says about a run, and its exit code.

From README.md, "Use it":

> When any run ends, its last line states what it computed, how many names it bound from outside the root and what it sent.
>
> When the server cannot be reached or `TESTTORRENT_URL` is not set, every test runs and the last line ends with `not shared`.
>
> When every test passed, in this run or an earlier one, pytest exits with code 0.

From costs.md, "How the numbers are counted":

> Every run prints them as its last line:
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Counts:
    """The four numbers of the last line, and whether the run shared them."""

    computed: int
    bound: int
    nodes: int
    requests: int
    shared: bool
    changed: int = 0


def before(answered: int, to_run: int, peers: int) -> str:
    """Say how many tests are answered earlier, how many are to run and how many peers."""
    return f"testtorrent: {answered:,} answered earlier, {to_run:,} to run, {peers:,} peers"


def last_line(counts: Counts) -> str:
    """Say what was computed, bound and sent, and `not shared` when it was not."""
    line = (
        f"testtorrent: computed {counts.computed:,} questions, bound {counts.bound:,} names, "
        f"sent {counts.nodes:,} nodes, {counts.requests:,} requests"
    )
    if counts.changed:
        line = f"{line}, {counts.changed:,} answers not shared: a file changed during the run"
    return line if counts.shared else f"{line}, not shared"
