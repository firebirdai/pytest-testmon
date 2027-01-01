"""What one invocation is told from outside: the server, the project key and the number of peers."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

OPTION = "--testtorrent"
URL = "TESTTORRENT_URL"
KEY = "TESTTORRENT_API_KEY"


class Unset(Exception):
    """A variable the run needs is unset; the message is its name."""


@dataclass(frozen=True)
class Settings:
    url: str
    api_key: str = field(repr=False)
    directory: Path
    peers: int


def cores() -> int:
    """The processor cores this process may use."""
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1


def read(environ: Mapping[str, str], directory: Path) -> Settings:
    for variable in (URL, KEY):
        if not environ.get(variable):
            raise Unset(variable)
    return Settings(environ[URL], environ[KEY], directory, cores())
