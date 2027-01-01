"""An ordered list of a run's events, followed from a cursor (Server-Sent Events).

Holds in memory: the cursor and the unexpired starts, one entry per question.
"""

from testtorrent.lib.feed.core import Starts

__all__ = ["Starts"]
