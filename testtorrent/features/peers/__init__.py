"""Keeps N peer processes busy until nothing is open. Every worker is a peer: twelve workers in one job and twelve jobs on twelve pull requests are the same thing.

Holds in memory: the launcher holds the list of unstarted files and N process
handles, for the whole run. A peer process holds one batch and then ends.
"""

from testtorrent.features.peers.board import Board
from testtorrent.features.peers.launcher import BATCH, run_peers, test_files

__all__ = ["BATCH", "Board", "run_peers", "test_files"]
