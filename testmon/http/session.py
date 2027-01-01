"""Authenticated HTTP transport and execution resources for TestTorrent v2."""

import json
import socket
import urllib3
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager, nullcontext, suppress
from testmon.graph import ProtocolError
from testmon.http.problem import Problem
from threading import Lock
from time import monotonic, sleep
from typing import TypeVar
from urllib.parse import urlsplit
from urllib3.util import Retry, Timeout


# Longer than the slowest exchange measured; a silent service is then left alone.
READ_TIMEOUT = 60


RETRYABLE = (408, 429, 500, 502, 503, 504)


# Short and bounded: a run does not wait long for a service it can do without.
REQUIRED = Retry(
    total=3,
    read=1,
    other=0,
    redirect=0,
    allowed_methods={"GET", "POST", "PUT", "DELETE"},
    status_forcelist=RETRYABLE,
    backoff_factor=0.25,
    backoff_jitter=0.25,
    backoff_max=2,
    retry_after_max=2,
    raise_on_status=False,
)


CONNECT_ONLY = REQUIRED.new(read=0, status=0)


UPLOAD_TARGET = 4 * 1024 * 1024


MAX_REQUEST_BYTES = 64 * 1024 * 1024


class SessionError(RuntimeError):
    """A failed v2 HTTP resource request."""


class ResourceError(SessionError):
    def __init__(self, status: int, operation: str, raw=None):
        # What the refused request was about, where the caller knows.
        self.rejected: set[str] = set()
        self.status = status
        try:
            self.problem = None if raw is None else Problem.parse(raw, status)
        except ProtocolError:
            # A proxy's own error page is not a TestTorrent problem.
            self.problem = None
        detail = self.problem.detail if self.problem is not None else f"HTTP {status}"
        super().__init__(f"TestTorrent {operation}: {detail}")


def unavailable(error: Exception) -> bool:
    """Whether the service could not be reached or could not answer."""
    if isinstance(error, ResourceError):
        return error.status >= 500 or error.status in (408, 429)
    return isinstance(error, SessionError)


Record = TypeVar("Record")


def result_batches(
    rows: Iterable[tuple[str, Record]], *, limit: int, overhead: int = 0
) -> Iterator[dict[str, Record]]:
    """Bound the working batch before serializing the request. Keep a case atomic."""
    batch = {}
    size = overhead
    for name, record in rows:
        cost = len(json.dumps({name: record}, separators=(",", ":"), allow_nan=False))
        if batch and (size + cost > UPLOAD_TARGET or len(batch) >= limit):
            yield batch
            batch = {}
            size = overhead
        batch[name] = record
        size += cost
    if batch:
        yield batch


class ApiSession:
    file_created = False
    # How long an open run keeps sending a request the service has not answered.
    # Identical requests have one effect, so a result is kept until it arrives.
    retry_seconds = 0.0

    def use(self, capabilities):
        """Keep the JSON-RPC transport when a store opens its execution."""

    def __init__(
        self,
        url: str,
        api_key: str,
        timeout: float,
        *,
        read_timeout: float | None = None,
        timing=None,
    ):
        self._read_timeout = timeout if read_timeout is None else read_timeout
        self._url = url
        self._timing = timing
        endpoint = urlsplit(url)
        if (
            endpoint.scheme not in {"http", "https"}
            or not endpoint.hostname
            or endpoint.username is not None
            or endpoint.query
            or endpoint.fragment
        ):
            raise SessionError("Expected an HTTP(S) TestTorrent base URL")
        self._pool = urllib3.PoolManager(
            timeout=Timeout(connect=timeout, read=self._read_timeout)
        )
        self._headers = {"content-type": "application/json", "x-api-key": api_key}
        self.counts: Counter[str] = Counter()
        self.sent_bytes: Counter[str] = Counter()
        self.received_bytes: Counter[str] = Counter()
        self.retries: Counter[str] = Counter()
        self._event_lock = Lock()
        self._event_response = None
        self._events_stopped = False

    def separate_connection(
        self, timeout: float, *, read_timeout: float | None = None
    ) -> "ApiSession":
        session = ApiSession(
            self._url,
            self._headers["x-api-key"],
            timeout,
            read_timeout=read_timeout,
            timing=self._timing,
        )
        session.retry_seconds = self.retry_seconds
        return session

    def api_version(self) -> str:
        """The version the server's public OpenAPI document states; no key is sent."""
        self.counts["version"] += 1
        try:
            response = self._pool.request(
                "GET",
                self._url.rstrip("/") + "/openapi/json",
                redirect=False,
                retries=REQUIRED,
            )
            if response.status >= 500 or response.status in (408, 429):
                raise ResourceError(response.status, "version")
            if response.status != 200:
                return ""
            return str(json.loads(response.data)["info"]["version"])
        except (OSError, urllib3.exceptions.HTTPError) as exc:
            raise SessionError("TestTorrent service could not be reached") from exc
        except (ValueError, KeyError, TypeError):
            return ""

    def close(self) -> None:
        self.stop_events()
        self._pool.clear()

    def stop_events(self) -> None:
        """Interrupt an active event read without waiting for a heartbeat."""
        with self._event_lock:
            self._events_stopped = True
            connection = (
                self._event_response.connection
                if self._event_response is not None
                else None
            )
            if connection is not None and connection.sock is not None:
                with suppress(OSError):
                    connection.sock.shutdown(socket.SHUT_RDWR)

    def request(
        self,
        method: str,
        path: str,
        payload: object = None,
        *,
        operation: str,
        replayable: bool = True,
        headers: Mapping[str, str] | None = None,
    ):
        """Request a JSON resource on the authenticated server's origin."""
        self._relative(path)
        body = (
            None
            if payload is None
            else json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
        )
        size = len(body) if body is not None else 0
        if size > MAX_REQUEST_BYTES:
            raise SessionError(
                f"TestTorrent {operation} exceeds the 64 MiB request limit"
            )
        supplied = self._headers if headers is None else {**self._headers, **headers}
        span = (
            self._timing.rpc(operation, supplied, size)
            if self._timing
            else nullcontext(supplied)
        )
        self.counts[operation] += 1
        self.sent_bytes[operation] += size
        try:
            with span as traced:
                response = self._send(method, path, body, traced, replayable)
            self.received_bytes[operation] += len(response.data)
            if response.retries is not None:
                self.retries[operation] += len(response.retries.history)
            if response.status in (204, 304):
                if response.data:
                    raise ProtocolError("a bodyless response contained JSON")
                return None
            decoded = json.loads(response.data) if response.data else None
            if not 200 <= response.status < 300:
                raise ResourceError(response.status, operation, decoded)
            return decoded
        except (OSError, urllib3.exceptions.HTTPError, ValueError) as exc:
            self.close()
            raise SessionError(f"TestTorrent {operation} could not complete") from exc

    def _send(self, method, path, body, headers, replayable):
        deadline = monotonic() + (self.retry_seconds if replayable else 0)
        delay = 0.25
        while True:
            try:
                response = self._pool.request(
                    method,
                    self._url.rstrip("/") + path,
                    body=body,
                    headers=headers,
                    redirect=False,
                    retries=REQUIRED if replayable else CONNECT_ONLY,
                )
                if response.status not in RETRYABLE or monotonic() >= deadline:
                    return response
            except (OSError, urllib3.exceptions.HTTPError):
                if monotonic() >= deadline:
                    raise
                self._pool.clear()
            sleep(delay)
            delay = min(delay * 2, 2)

    @staticmethod
    def _relative(path: str) -> None:
        if not path.startswith("/v2/"):
            raise SessionError("expected a relative TestTorrent resource path")

    @contextmanager
    def events(self, path: str, cursor: str | None):
        """Open one authenticated SSE stream with an optional last-applied event ID."""
        self._relative(path)
        headers = {**self._headers, "accept": "text/event-stream"}
        if cursor is not None:
            headers["Last-Event-ID"] = cursor
        timing = (
            self._timing.rpc("events", headers, 0)
            if self._timing
            else nullcontext(headers)
        )
        self.counts["events"] += 1
        response = None
        try:
            with timing as traced:
                response = self._pool.request(
                    "GET",
                    self._url.rstrip("/") + path,
                    headers=traced,
                    preload_content=False,
                    retries=CONNECT_ONLY,
                    redirect=False,
                )
                if response.status != 200:
                    raw = response.read(64 * 1024)
                    raise ResourceError(
                        response.status, "events", json.loads(raw) if raw else None
                    )
                if (
                    response.headers.get("Content-Type", "").split(";", 1)[0]
                    != "text/event-stream"
                ):
                    raise ProtocolError("events resource did not return an SSE stream")
                with self._event_lock:
                    if self._events_stopped:
                        raise SessionError("TestTorrent event stream stopped")
                    self._event_response = response
                yield response
        except (OSError, urllib3.exceptions.HTTPError) as exc:
            raise SessionError("TestTorrent event stream interrupted") from exc
        finally:
            if response is not None:
                with self._event_lock:
                    if self._event_response is response:
                        self._event_response = None
                response.close()
                response.release_conn()
