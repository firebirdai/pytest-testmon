"""Asks and publishes over the generated client. Every store error is caught here."""

import json
import threading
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
from testtorrent.proof.models.publish_request import PublishRequest
from testtorrent.proof.models.publish_request_shared import PublishRequestShared
from testtorrent.proof.models.publish_response import PublishResponse
from testtorrent.proof.models.question import Question
from testtorrent.proof.models.records_request import RecordsRequest
from testtorrent.proof.models.records_response import RecordsResponse

MOST = 5000
_MOST_BYTES = 8_000_000
_ENVELOPE = 1_000  # job and braces
_FAILURES, _REST_SECONDS = 3, 30.0
_MOST_WAITING = 1000  # unsent proofs; past it the oldest are dropped and their tests stay unproved
_MOST_HELD = 10_000  # group names remembered as stored; a forgotten one is sent again


class Store:
    """One job's connection to the store; a failed call never raises."""
    def __init__(self, address: str, key: str, job: str):
        self._client = AuthenticatedClient(
            base_url=address, token=key, auth_header_name="X-Api-Key", prefix="", timeout=httpx2.Timeout(5.0),
            httpx_args={"event_hooks": {"response": [self._count]}},
        )
        self._job = self.job = job
        self._waiting: list[tuple[Proof, dict[str, str]]] = []  # each with the group it names
        self._lock = threading.RLock()
        self._failures = 0
        self._rest_until = 0.0
        self.unreachable = False
        self.asks = 0
        self.publishes = 0
        self.fetches = 0
        self.bytes = 0  # request and response bodies
        self.held: dict[str, None] = {}  # names the store already has, oldest first

    def holds(self, names) -> None:
        """Note groups the store has."""
        self.held.update(dict.fromkeys(names))
        while len(self.held) > _MOST_HELD:
            del self.held[next(iter(self.held))]

    def _count(self, response: httpx2.Response) -> None:
        response.read()
        self.bytes += len(response.request.content) + len(response.content)

    def records(self, tests: list[str], shared: list[str]) -> RecordsResponse | None:
        """Fetch the observations of these tests and the named groups; None when there is no reply."""
        body = RecordsRequest(self._job, tests, shared)
        with self._lock:
            reply = self._call(lambda: records.sync(client=self._client, body=body), RecordsResponse)
            self.fetches += reply is not False
        return reply if isinstance(reply, RecordsResponse) else None

    def ask(self, questions: list[tuple[str, str]]) -> dict[tuple[str, str], str]:
        """Answer per question. A question missing from the result was not answered."""
        answers: dict[tuple[str, str], str] = {}
        for start in range(0, len(questions), MOST):
            part = questions[start : start + MOST]
            body = AskRequest(self._job, [Question(test, fingerprint) for test, fingerprint in part])
            with self._lock:
                reply = self._call(lambda: ask.sync(client=self._client, body=body), AskResponse)
                self.asks += reply is not False
            if isinstance(reply, AskResponse):
                answers.update({question: answer.value for question, answer in zip(part, reply.answers)})
        return answers

    def claim(self, questions: list[tuple[str, str]], seconds: int) -> bool:
        """False only when another job holds one of these. No reply means: run the test."""
        body = ClaimRequest(self._job, self._job, seconds, [Question(test, f) for test, f in questions])
        with self._lock:
            reply = self._call(lambda: claim.sync(client=self._client, body=body), ClaimResponse)
            self.asks += reply is not False
        return not isinstance(reply, ClaimResponse) or all(reply.granted)

    def publish(self, proof: Proof, parts: dict[str, str] | None = None) -> None:
        """Send this proof now, with anything still waiting."""
        with self._lock:
            self.queue(proof, parts)
            self.flush()

    def queue(self, proof: Proof, parts: dict[str, str] | None = None) -> None:
        """Hold a proof, with the group it names, until the next flush."""
        with self._lock:
            self._waiting.append((proof, parts or {}))
            del self._waiting[:-_MOST_WAITING]

    def flush(self, last: bool = False) -> None:
        """Send what is waiting; what cannot be sent stays queued."""
        with self._lock:
            if last:
                self._rest_until = 0.0
            while self._waiting:
                part, shared = self._next_body()
                body = PublishRequest(self._job, part)
                if shared:
                    body.shared = PublishRequestShared()
                    body.shared.additional_properties = shared
                reply = self._call(lambda: publish.sync(client=self._client, body=body), PublishResponse)
                self.publishes += reply is not False
                if not isinstance(reply, PublishResponse):
                    return  # kept, and sent with the next one
                self.holds(shared)
                del self._waiting[: len(part)]

    def _next_body(self) -> tuple[list[Proof], dict[str, str]]:
        """The longest prefix of the queue, with the shared parts it names, under both limits."""
        proofs: list[Proof] = []
        shared: dict[str, str] = {}
        size = _ENVELOPE
        for proof, parts in self._waiting[:MOST]:
            more = len(json.dumps(proof.to_dict())) + 2
            new = {n: part for n, part in parts.items() if n not in self.held and n not in shared}
            if new:
                more += len(json.dumps(new))
            # SHORTCUT: one proof whose own body passes 8 MB is sent alone; split records if that happens.
            if proofs and size + more > _MOST_BYTES:
                break
            proofs.append(proof)
            size += more
            shared.update(new)
        return proofs, shared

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
