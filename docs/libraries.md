# Libraries

A library knows nothing about tests. Each one is a known solution, named here.

## graph

Names things by the hash of their content and links parents to children.

- A **node** is some bytes plus the names of its children. Its name is the SHA-256 of both.
- A **tree** is a node whose children are named entries, like a Git tree. A checkout is a tree of directories and files. A structured config file is a tree of its keys.
- A **closure** is the set of nodes one thing reaches. It is itself a node, so two test files with the same imports share one closure.
- Changing one leaf changes only the names on its path to the root.

Reads and holds: the nodes it is asked about. Nothing is kept between calls.
Solution: Git objects; the Merkle tree of BitTorrent v2 (BEP 52). Hash from the standard library.

- An input tree is a scope group, then `page:` groups by the hex digits of sha256 of the slot, and the edge to the input node has the slot as its role.

## store (server)

Everything that touches Fluree. Four operations:

| Operation | Does |
|---|---|
| `get(name)` | Returns a node or nothing. |
| `put_if_absent(name, node)` | Stores a node unless it exists. Safe to repeat. |
| `swap_root(key, old, new)` | Moves a root from `old` to `new`, or fails if it is no longer `old`. The caller retries a bounded number of times. |
| `list(prefix)` | Lists names under a prefix. |

When Fluree answers "too much unindexed data, retry later", the store waits as told and retries.

Reads and holds: one request's worth. Memory is one arena per request, freed when the reply is sent.
Solution: content-addressed key-value store with compare-and-set.
Not yet: root updates use one process-wide lock, so only one server replica is safe.

## feed (server)

An ordered list of events per run that a reader follows from a cursor.

- Sent as Server-Sent Events. A reader that reconnects sends the last event id it applied and continues from there.
- At most 256 events are kept per run. A reader further behind is told to read the plan again and continue from the plan's cursor. The server never holds a backlog for a slow reader.

Reads and holds: at most 256 events per live run.
Solution: Server-Sent Events with `Last-Event-ID`; snapshot plus log, as in a Kubernetes watch.

## wire

HTTP and JSON between client and server.

- Results are sent in numbered batches. Sending the same number again changes nothing, so a lost reply is handled by sending again.
- Errors are problem documents (RFC 9457).
- The client retries with backoff until a deadline, then carries on without sharing.

Solution: at-least-once delivery with idempotent writes; `urllib3` retry in the client.

`lib/wire` is generated from the server's OpenAPI document and is never typed by hand. Copy the
document to `testtorrent/lib/wire/openapi.json`, then run `datamodel-codegen`.

Solution: datamodel-code-generator, `TypedDict` output
(https://datamodel-code-generator.koxudaxi.dev/), configured in `pyproject.toml`; `--check` fails on
drift. It adds no runtime dependency. openapi-python-client was not taken: its clients need httpx
and attrs. Deviation: only the types are generated. The transport, with its paths and headers, is
written by hand on `urllib`, because the generator's client output is experimental and needs httpx2.

## fingerprint (client)

Records what a piece of code read while it ran: files opened, modules imported, functions entered, config keys looked up, environment variables read.

- The result is a set of graph nodes, as small as can be observed reliably: a key in a config file where the lookup is seen, otherwise the file.
- An input is named by its slot.
- What was read becomes the inputs of the question. An edit to something not read does not change the question.

Reads and holds: the reads of the test now running. Sent with its result, then dropped.
Solution: Python's audit hook (PEP 578) for file and import events. coverage.py for which functions and lines ran: it is the standard tool, it works on Python 3.11, which Service Platform runs, and it uses `sys.monitoring` by itself on 3.12 and later. We write no tracer of our own.
Cost: tracing the collection of the full Service Platform suite takes about 335 s against 43 s untraced. That is paid once per changed file and shared as a discovery answer, never once per worker or per run.

What a module reads while it is being imported belongs to the module. Every test that uses the module has read it too, whichever test caused the import, and in whichever process.
