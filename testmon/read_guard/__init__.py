"""Mark the client's own reads, so they are not recorded as inputs."""

from testmon.read_guard.core import reading_input

__all__ = ["reading_input"]
