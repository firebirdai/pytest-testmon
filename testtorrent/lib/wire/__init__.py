"""HTTP and JSON between client and server, as API 1.2 (openapi.json) states it.

Holds in memory: one request and its reply, and the two batch numbers of a run.
"""

from testtorrent.lib.wire.core import Refused, Run, Unavailable, View

__all__ = ["Refused", "Run", "Unavailable", "View"]
