"""Makes ``pytest -n N`` share results through pytest-xdist's scheduler hook. Kept for compatibility. Every xdist worker still imports the whole suite, because xdist requires it.

Holds in memory: in the controller, the node ids not yet sent to a worker.
"""

from testtorrent.features.xdist.core import Queue, scheduler

__all__ = ["Queue", "scheduler"]
