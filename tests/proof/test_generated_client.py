"""Drive the generated client against the real server and a real Fluree."""

import os
import socket
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from testtorrent.proof import AuthenticatedClient
from testtorrent.proof.api.default import ask, claim, publish
from testtorrent.proof.models import (
    Answer,
    AskRequest,
    AskResponse,
    ClaimRequest,
    ClaimResponse,
    Proof,
    ProofVerdict,
    PublishRequest,
    PublishResponse,
    Question,
)

SERVER = Path(os.environ.get("TESTTORRENT_SERVER_BINARY", "testtorrent-server-not-given"))  # the server is not in this repository
FLUREE = ("127.0.0.1", 18931)


def _reachable(address: tuple[str, int]) -> bool:
    try:
        with socket.create_connection(address, timeout=1):
            return True
    except OSError:
        return False


@pytest.fixture
def base_url(tmp_path):
    if not SERVER.exists() or not _reachable(FLUREE):
        pytest.skip("needs TESTTORRENT_SERVER_BINARY and Fluree on 127.0.0.1:18931")
    key_file = tmp_path / "key"
    key_file.write_text("test-key")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    process = subprocess.Popen(
        [str(SERVER)],
        env={
            "TT_ADDRESS": "127.0.0.1",
            "TT_PORT": str(port),
            "TT_API_KEY_FILE": str(key_file),
            "TT_FLUREE_URL": f"http://{FLUREE[0]}:{FLUREE[1]}",
            "TT_LEDGER": f"client-gen-{uuid.uuid4().hex[:8]}",
        },
    )
    try:
        deadline = time.monotonic() + 15
        while not _reachable(("127.0.0.1", port)):
            assert process.poll() is None and time.monotonic() < deadline, "server did not start"
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(timeout=10)


def test_ask_claim_publish(base_url):
    question = Question(test="t", fingerprint="f")
    with AuthenticatedClient(base_url=base_url, token="test-key", prefix="", auth_header_name="X-Api-Key") as client:
        before = ask.sync(client=client, body=AskRequest(job="j", questions=[question]))
        assert isinstance(before, AskResponse)
        assert before.answers == [Answer.UNKNOWN]

        claimed = claim.sync(client=client, body=ClaimRequest(job="j", holder="h", ttl_seconds=60, questions=[question]))
        assert isinstance(claimed, ClaimResponse)
        assert claimed.granted == [True]

        proof = Proof(test="t", fingerprint="f", verdict=ProofVerdict.PASSED)
        published = publish.sync(client=client, body=PublishRequest(job="j", proofs=[proof]))
        assert isinstance(published, PublishResponse)
        assert (published.added, published.present) == (1, 0)

        after = ask.sync(client=client, body=AskRequest(job="j", questions=[question]))
        assert isinstance(after, AskResponse)
        assert after.answers == [Answer.PASSED]
