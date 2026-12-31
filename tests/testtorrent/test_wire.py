"""The behaviour of how ``lib/wire`` comes to be, named by its sentence in docs/libraries.md."""

import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]


def test_lib_wire_is_generated_from_the_servers_openapi_document_and_is_never_typed_by_hand():
    check = subprocess.run(
        [sys.executable, "-m", "datamodel_code_generator", "--check"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
    )

    assert check.returncode == 0, check.stdout + check.stderr
