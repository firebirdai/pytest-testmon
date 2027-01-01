# TestTorrent

TestTorrent runs each test once for the inputs it read and shares the result with every other run, while those runs are still going.

It is a pytest plugin and a server. The ideas are BitTorrent's: a result is a piece named by its content, runs that want the same piece form a swarm, and a finished piece is announced to everyone still waiting for it.

These pages describe the system the code is written to. Where the code does not do this yet, the page says so under "Not yet".

## What you can rely on

1. A test proven on these inputs is not run again, by anyone, on any pull request.
2. A change reruns exactly the tests that read what changed.
3. A failure is never hidden by an older pass or a pass that raced it.
4. A run never waits for another run.
5. Cost follows the size of the change, not the size of the suite or the history.
6. An outage costs sharing, never coverage.

## Use it

```
pip install pytest-testmon    # the package keeps this name until it is renamed
pytest --testtorrent-peers 12
```

The server address comes from `TESTTORRENT_URL`. With no server reachable, every test runs and the summary says the run was not shared.

`pytest -n 12` with pytest-xdist also works. It shares results but every worker still imports the whole suite, so prefer `--testtorrent-peers`.

## How a run goes

1. **Pin.** The client hashes the checkout into a tree. Only nodes the server lacks are sent.
2. **Ask.** The client names the questions it wants answered: one for discovering each test file, one for each test's setup, body and cleanup.
3. **Plan.** The server replies with what is already answered and what is open.
4. **Work.** Each peer picks an open file nobody has started, says it is starting, collects that file, runs its open tests and reports each result as it finishes.
5. **Hear.** When any peer anywhere answers a question, every run that asked it is told at once and drops it from its queue.
6. **Close.** The run ends. Its answers stay for everyone.

## The pieces

| Piece | What it is |
|---|---|
| Client | The pytest plugin. Works out what each test read, asks what remains, runs it, reports. |
| Server | Holds the shared graph, tells each run what remains, tells live runs when a peer answers. |
| Store | Fluree, used through four operations only. |

Libraries know nothing about tests and are used by every feature. A feature is one behaviour a user can name, in one folder, built on the libraries.

- [Libraries](libraries.md): graph, store, feed, wire, fingerprint
- [Server features](server.md): open a run, exchange, ask, start, report, plan and follow, close and retain
- [Client features](client.md): peers, discover, record, publish, xdist compatibility
- [What each operation costs](costs.md)
- [BitTorrent to TestTorrent](bittorrent.md)

## Where to change what

| To change | Go to |
|---|---|
| How anything is named or hashed | `lib/graph` |
| Anything that touches Fluree | server `lib/store` |
| What a slow reader is told, or how many events are kept | server `lib/feed` |
| Error bodies, batching, resending | `lib/wire` |
| What counts as "read" by a test (files, functions, config keys, environment) | client `lib/fingerprint` |
| When a question counts as answered | server `features/ask` |
| What happens when two results disagree | server `features/report` |
| What is told to a live run | server `features/plan` |
| What is kept and what is removed | server `features/close_retain` |
| Which file a peer picks next | client `features/peers` |
| How many files a peer process runs before it exits | client `features/peers` |
| What is traced at collection | client `features/discover` |
| What is sent after each test | client `features/publish` |
| Behaviour under `pytest -n` | client `features/xdist` |

## Rules of the code

- A feature uses libraries. It never reaches into another feature and never defines its own version of a library's types. The lint fails otherwise.
- Every file opens with one sentence saying what it is responsible for, then what it reads and what it holds in memory and for how long.
- Every behaviour is a test whose name is the sentence that describes it.
- Nothing is invented where a known solution exists. [BitTorrent to TestTorrent](bittorrent.md) and [Libraries](libraries.md) name the solution each piece uses.
