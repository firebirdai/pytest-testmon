"""Answers "what tests does this file contain, and what did collecting it read". Discovery is a question like any other, answered once and shared.

Holds in memory: the file being collected. Its closure is sent when the file is
collected and then dropped.
"""

from testtorrent.features.discover.core import closure_of, declare, declare_test

__all__ = ["closure_of", "declare", "declare_test"]
