"""Explicit file dependencies for tests that read data outside Python coverage."""

from contextvars import ContextVar
from hashlib import sha256
import os
from pathlib import Path

FILE_INPUT_PREFIX = "@testmon-file:"
active_files: ContextVar[tuple[Path, dict[str, str | None]] | None] = ContextVar(
    "testmon_active_files", default=None
)


def _identity(data: bytes | None) -> str:
    # Absence is different from an empty file.
    return sha256(b"missing" if data is None else b"file\0" + data).hexdigest()


def _inside(path: Path, root: Path) -> bool:
    try:
        return path.resolve().is_relative_to(root)
    except (OSError, RuntimeError):
        return False


def file_identity(root: Path, name: str) -> str | None:
    relative = Path(name.removeprefix(FILE_INPUT_PREFIX))
    path = root / relative
    if relative.is_absolute() or ".." in relative.parts or not _inside(path, root):
        return None
    try:
        return _identity(path.read_bytes())
    except FileNotFoundError:
        return _identity(None)
    except OSError:
        return None


def read_text(path: str | Path, *, encoding: str = "utf-8") -> str:
    """Read text and record the read or missing file for the current test."""
    target = Path(path)
    scope = active_files.get()
    if scope is None:
        return target.read_text(encoding=encoding)
    root, observed = scope
    lexical = Path(os.path.abspath(target))
    if lexical.is_relative_to(root) and _inside(lexical, root):
        name = FILE_INPUT_PREFIX + lexical.relative_to(root).as_posix()
    else:
        # An input outside the checkout can never authorize a skip.
        observed[FILE_INPUT_PREFIX + "/"] = None
        return target.read_text(encoding=encoding)
    identity = None
    try:
        data = target.read_bytes()
        identity = _identity(data)
        return data.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
    except FileNotFoundError:
        identity = _identity(None)
        raise
    finally:
        if observed.setdefault(name, identity) != identity:
            # No single input identity describes both reads.
            observed[name] = None
