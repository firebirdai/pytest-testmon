"""The job's settings: read once, then removed, so that a process a test starts is not part of the job."""

import os
import uuid
from typing import TypedDict

STORE, KEY_FILE = "TESTTORRENT_STORE", "TESTTORRENT_API_KEY_FILE"
JOB, CLAIM_SECONDS = "TESTTORRENT_JOB", "TESTTORRENT_CLAIM_SECONDS"


class Settings(TypedDict):
    """What an xdist worker is handed through `workerinput`: the key's file, never the key."""

    address: str
    key_file: str
    job: str
    # SHORTCUT: one claim length for every test; a longer test may run twice. Upgrade: length from its recorded duration.
    claim_seconds: int


def take_settings() -> Settings | None:
    """The settings of this process, removed from its environment; None without a store address."""
    if not os.environ.get(STORE):
        return None
    return Settings(
        address=os.environ.pop(STORE),
        key_file=os.environ.pop(KEY_FILE, ""),
        job=os.environ.pop(JOB, "") or uuid.uuid4().hex,
        claim_seconds=int(os.environ.pop(CLAIM_SECONDS, "600")),
    )
