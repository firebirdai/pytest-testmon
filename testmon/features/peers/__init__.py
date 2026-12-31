"""Keeps N peer processes busy until nothing is open. Every worker is a peer: twelve workers in one job and twelve jobs on twelve pull requests are the same thing.

Holds in memory: the launcher holds the list of unstarted files and N process
handles, for the whole run. A peer process holds one batch and then ends.

Without a service the files are taken in order and nothing is shared.
"""

from testmon.features.peers.board import Board
from testmon.features.peers.launcher import Picker, run_peers

__all__ = ["Board", "Picker", "run_peers"]
