"""Sends each result as it happens, using ``lib/wire``.

Holds in memory: the batch being sent.
"""

from testtorrent.features.publish.core import Publisher, answer

__all__ = ["Publisher", "answer"]
