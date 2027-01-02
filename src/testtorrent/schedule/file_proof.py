"""A file whose every test ended well is a proof too, named `path::<all passed>`. The controller's work;
voiding one belongs to the worker whose test failed (`failed_proofs` in `records.py`).

Its record is the file's test ids and the union of what those tests depend on outside the file itself;
the fingerprint binds the whole content of the file.
"""

import json

from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.selection_testmon import Selection

from .records import Deps, name_of_all_passed


def file_proof(path: str, ids: list[str], observations: list[Deps], content: str, selection: Selection) -> Proof | None:
    """The proof of a whole file from one observation of each of its tests."""
    union: dict[str, set[int]] = {}
    for deps in observations:
        for file, checksums in deps.items():
            if file != path:
                union.setdefault(file, set()).update(checksums)
    found = {file: sorted(checksums) for file, checksums in union.items()}
    fingerprint = selection.whole(found, content)
    if fingerprint is None:
        return None
    record = json.dumps({"tests": ids, "deps": found})
    return Proof(name_of_all_passed(path), fingerprint, ProofVerdict("passed"), record=record)
