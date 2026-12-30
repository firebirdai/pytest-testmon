"""The JSON-RPC session transport offered by Testmon's v2 API."""

import json
from collections.abc import Callable, Iterable, Iterator
from contextlib import nullcontext
from typing import TypeVar
from urllib.parse import urlsplit

import urllib3
from urllib3.util import Retry, Timeout


RESPONSE_TIMEOUT = 300
# Retry identical, execution-scoped result batches. The server deduplicates published events.
REPLAYABLE = frozenset(
    {
        "fetch_unknown_files",
        "determine_tests",
        "filenames",
        "all_test_executions",
        "get_execution_results",
        "fetch_attribute",
        "fetch_saving_stats",
        "live_test_inputs",
        "insert_test_file_fps",
        "finish_execution",
    }
)
REQUIRED = Retry(
    total=8,
    read=2,
    other=0,
    redirect=0,
    allowed_methods={"POST"},
    status_forcelist=(408, 429, 500, 502, 503, 504),
    backoff_factor=0.5,
    backoff_jitter=0.5,
    backoff_max=30,
    retry_after_max=30,
    raise_on_status=False,
)
CONNECT_ONLY = REQUIRED.new(read=0, status=0)

UPLOAD_TARGET = 4 * 1024 * 1024
MAX_REQUEST_BYTES = 64 * 1024 * 1024


class SessionError(RuntimeError):
    """A failed v2 session call. An explicit v2 run must report the failure."""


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


class V2Session:
    file_created = False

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
            raise SessionError("Expected an HTTP(S) Testmon base URL")
        self._pool = urllib3.PoolManager(
            timeout=Timeout(connect=timeout, read=self._read_timeout)
        )
        self._optional = False
        self._endpoint = url.rstrip("/") + "/v2/session"
        self._headers = {"content-type": "application/json", "x-api-key": api_key}
        self._sequence = 0

    def separate_connection(self, timeout: float) -> "V2Session":
        peer = V2Session(
            self._url, self._headers["x-api-key"], timeout, timing=self._timing
        )
        peer._optional = True
        return peer

    def close(self) -> None:
        self._pool.clear()

    def _exchange(self, method: str, body: bytes) -> bytes:
        request = (
            self._timing.rpc(method, self._headers, len(body))
            if self._timing
            else nullcontext(self._headers)
        )
        retries = REQUIRED if method in REPLAYABLE else CONNECT_ONLY
        with request as headers:
            response = self._pool.request(
                "POST",
                self._endpoint,
                body=body,
                headers=headers,
                redirect=False,
                retries=False if self._optional else retries,
            )
            if response.status != 200:
                raise SessionError(
                    f"Testmon v2 {method} returned HTTP {response.status}"
                )
            return response.data

    def __getattr__(self, method: str) -> Callable[..., object]:
        if method.startswith("_"):
            raise AttributeError(method)

        def call(*args: object) -> object:
            if (
                method == "insert_test_file_fps"
                and args
                and isinstance(args[0], dict)
                and args[0]
            ):
                reports, rest = args[0], args[1:]
                result = None
                overhead = len(json.dumps(rest, separators=(",", ":"))) + 128
                for batch in result_batches(
                    reports.items(), limit=len(reports), overhead=overhead
                ):
                    result = send(batch, *rest)
                return result
            return send(*args)

        def send(*args: object) -> object:
            self._sequence += 1
            identifier = str(self._sequence)
            body = json.dumps(
                {"jsonrpc": "2.0", "id": identifier, "method": method, "params": args},
                separators=(",", ":"),
                allow_nan=False,
            ).encode()
            if len(body) > MAX_REQUEST_BYTES:
                raise SessionError(
                    f"Testmon v2 {method} exceeds the server's 64 MiB request limit"
                )
            try:
                payload = self._exchange(method, body)
                decoded: object = json.loads(payload)
            except (OSError, urllib3.exceptions.HTTPError, ValueError) as exc:
                self.close()
                raise SessionError(f"Testmon v2 {method} could not complete") from exc
            if (
                not isinstance(decoded, dict)
                or decoded.get("jsonrpc") != "2.0"
                or decoded.get("id") != identifier
            ):
                raise SessionError(f"Invalid Testmon v2 reply for {method}")
            if "error" in decoded:
                error = decoded["error"]
                code = error.get("code") if isinstance(error, dict) else None
                raise SessionError(f"Testmon v2 {method} failed with RPC code {code}")
            if "result" not in decoded:
                raise SessionError(f"Missing Testmon v2 result for {method}")
            return decoded["result"]

        return call
