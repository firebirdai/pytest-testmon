"""Names and signatures of the Zig module; text is JSON or one value per line, and no call opens a connection."""

def name(fact: str) -> str:
    """Fact JSON {"kind","value","edges"} in; {"id": ..., "node": canonical JSON} out."""

class Project:
    """A checkout read once, streaming: holds ids and names, never file contents."""

    def __init__(self, directory: str, test_files: str, ignored: str) -> None:
        """`test_files` and `ignored`: paths from `directory`, one per line; `.git` is always left out."""

    def root(self) -> str:
        """The id of the root."""

    def goals(self) -> str:
        """The id of the goals: one discovery question per test file."""

    def children(self, need: str) -> str:
        """`need` ids, one per line; their children ids, one per line, to ask about next."""

    def facts(self, need: str) -> str:
        """`need` ids, one per line; each fact as {"id": ..., "node": ...}, one per line, once, children first."""

def consumed(directory: str, trace: str, bound: str) -> str:
    """`trace`: path of `strace -f -y -e trace=%file,%process,%network,getdents64` output.

    `bound`: directory prefixes, one per line, whose files every answer binds (interpreter, system).
    Returns {"consumed": [{"slot": "file:a.py", "digest": hex|null} | {"slot": "listing:.", "digest": hex|null}],
    "installed": [absolute paths read under site-packages]} or {"not_shared": reason}.
    """
