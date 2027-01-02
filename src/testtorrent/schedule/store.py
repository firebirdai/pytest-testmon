"""The four verbs of the store over the generated client; every store error is caught here."""

import json
import time
from collections.abc import Callable

import httpx2

from testtorrent.proof import AuthenticatedClient
from testtorrent.proof.api.default import ask, claim, publish, records
from testtorrent.proof.models.ask_request import AskRequest
from testtorrent.proof.models.ask_response import AskResponse
from testtorrent.proof.models.claim_request import ClaimRequest
from testtorrent.proof.models.claim_response import ClaimResponse
from testtorrent.proof.models.proof import Proof
from testtorrent.proof.models.proof_verdict import ProofVerdict
from testtorrent.proof.models.publish_request import PublishRequest
from testtorrent.proof.models.publish_request_shared import PublishRequestShared
from testtorrent.proof.models.publish_response import PublishResponse
from testtorrent.proof.models.question import Question
from testtorrent.proof.models.records_request import RecordsRequest
from testtorrent.proof.models.records_response import RecordsResponse

__all__ = ["MOST", "Proof", "ProofVerdict", "Store"]

MOST = 5000
_MOST_BYTES = 8_000_000
_ENVELOPE = 1_000  # job and braces
_FAILURES, _REST_SECONDS = 3, 30.0


class Store:
    """One process's connection to the store; a failed call never raises, and nothing is kept to be sent later."""

    def __init__(self, address: str, key: str, job: str, role: str = "worker"):
        self._client = AuthenticatedClient(
            base_url=address, token=key, auth_header_name="X-Api-Key", prefix="", timeout=httpx2.Timeout(5.0),
            headers={"User-Agent": f"testtorrent-{role}"},
        )
        self._job = job
        self._failures = 0
        self._rest_until = 0.0
        self.unreachable = False
        self.asks = self.fetches = 0  # the decision reports its own requests

    def records(self, tests: list[str], shared: list[str]) -> RecordsResponse | None:
        """Fetch the observations of these tests and the named groups; None when there is no reply."""
        body = RecordsRequest(tests, shared)
        reply = self._call(lambda: records.sync(client=self._client, body=body), RecordsResponse)
        self.fetches += reply is not False
        return reply if isinstance(reply, RecordsResponse) else None

    def ask(self, questions: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
        """Answer per question. A question missing from the result was not answered."""
        answers: dict[tuple[str, str], str] = {}
        for start in range(0, len(questions), MOST):
            part = questions[start : start + MOST]
            body = AskRequest([Question(test, fingerprint) for test, fingerprint in part])
            reply = self._call(lambda: ask.sync(client=self._client, body=body), AskResponse)
            self.asks += reply is not False
            if isinstance(reply, AskResponse):
                answers.update({question: answer.value for question, answer in zip(part, reply.answers)})
        return answers

    def claim(self, questions: list[tuple[str, str]], seconds: int) -> bool:
        """False only when another job holds one of these. No reply means: run the test."""
        body = ClaimRequest(self._job, seconds, [Question(test, f) for test, f in questions])
        reply = self._call(lambda: claim.sync(client=self._client, body=body), ClaimResponse)
        self.asks += reply is not False
        return not isinstance(reply, ClaimResponse) or all(reply.granted)

    def publish(self, proofs: list[Proof], shared: dict[str, str] | None = None) -> bool:
        """Send now, in as few requests as the limits allow; what fails is dropped and stays unproved."""
        sent = True
        while proofs:
            count, size = 0, _ENVELOPE + len(json.dumps(shared or {}))
            for proof in proofs[:MOST]:
                size += len(json.dumps(proof.to_dict())) + 2
                # SHORTCUT: one proof whose own body passes 8 MB is sent alone; split records if that happens.
                if count and size > _MOST_BYTES:
                    break
                count += 1
            body = PublishRequest(self._job, proofs[:count])
            if shared:
                body.shared = PublishRequestShared()
                body.shared.additional_properties = shared
            reply = self._call(lambda: publish.sync(client=self._client, body=body), PublishResponse)
            sent &= isinstance(reply, PublishResponse)
            proofs, shared = proofs[count:], None
        return sent

    def _call(self, send: Callable[[], object], expected: type) -> object:
        """The reply, None when the call failed, False when no call was made."""
        if time.monotonic() < self._rest_until:
            return False
        try:
            reply = send()
        except Exception:  # any store error means: run the test
            reply = None
        if isinstance(reply, expected):
            self._failures = 0
            return reply
        self.unreachable = True
        self._failures += 1
        if self._failures >= _FAILURES:
            self._rest_until = time.monotonic() + _REST_SECONDS
        return None
