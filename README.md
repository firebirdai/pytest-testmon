# TestTorrent

**A test is a question over a versioned graph of facts. Running the test is only one way to establish the answer.**

TestTorrent is a pytest plugin. When anyone, in any pull request, has already answered the same question over the same facts, your run reports that answer and does not run the test. Every worker in every pull request is a peer: it publishes each answer the moment it has one and drops work the moment a peer answers it. When a peer answers a test that a run has not yet started, the run does not run it and reports the peer's answer.

## The promise

Adding another hundred pull requests whose code mostly overlaps costs about the sum of what is distinct in them. When four pull requests that each change a different function run at the same time, the sum of their last lines counts each distinct question once, apart from the duplicates a busy worker is allowed, and not once for each pull request. Work follows the change. It never follows the size of the suite, the number of pull requests or the age of the history. A run is told what is left to do, so even the reply to an unchanged run does not grow with the suite. When an unchanged suite that has grown tenfold with passing tests is run again, the last line shows the same number of requests. The reply follows what is left and what failed. When a fact a test observed differs from every earlier answer, the next run runs that test instead of reporting it answered earlier; the [limits of observation](docs/graph.md#limits-of-observation) say what is not observed.

Each call's answer is published when the call ends. When a run is killed after some of its tests have finished, the next run reports those tests as answered earlier. A test is answered once its fixtures' clean-ups have judged its call, so a run that was killed before cleaning up is followed by one that runs those calls again.

## Use it

```sh
pip install "testtorrent @ git+https://github.com/firebirdai/pytest-testmon@testtorrent-v1.0.0"
export TESTTORRENT_URL=https://testtorrent.example
export TESTTORRENT_API_KEY=...
pytest --testtorrent-peers 16
```

The tag `testtorrent-v1.0.0` is created when the code is published.

A test is counted as answered earlier only when the run did not execute it, or when a peer has failed it since the run executed it. A run that does not know a test is answered executes it.

`--testtorrent-peers N` replaces `-n N`. Every other pytest option means what it always means. When pytest is run with `--testtorrent-peers 4`, the first line says `4 peers` and every test is reported exactly once. When pytest is run with `--testtorrent-peers 4` and `-x`, the first line says `4 peers` and the run stops at the first failure.

When a test answered by a run of the whole suite is then chosen by its directory, its file, its node id, `-k` or `-m`, the run reports it as answered earlier.

To see what a test consumed:

```sh
pytest --testtorrent-why tests/test_tax.py::test_vat
```

When `--testtorrent-why` is given the id of an answered test, pytest prints the test's question, every dependency it consumed with its name and digest, one per line, and who answered it.

What you see:

```text
testtorrent: 59,811 answered earlier, 204 to run, 16 peers
...
204 passed, 59,811 answered earlier, 3 failed (answered earlier) in 41s
testtorrent: computed 204 questions, bound 3 names, sent 1,118 nodes, 41 requests
```

The counts count tests. When a run starts, its first line counts as answered earlier every test that already has an answer, whatever its verdict, and as to run every test that has none. When a test that failed, was skipped or failed as expected (`xfail`) is run again over the same facts, it is not executed, and it is reported and counted as answered earlier: a failed one with the same report, a skipped or `xfail` one without being labelled skipped or `xfail` again.

When any run ends, its last line states what it computed, how many names it bound from outside the root and what it sent.

A run over files whose every test has passed before computes nothing. It binds each outside name its tests depend on, such as an environment name, a package or a left-out file, and sends those answers. With three such names it prints exactly this last line:

```text
testtorrent: computed 0 questions, bound 3 names, sent 6 nodes, 8 requests
```

When the server cannot be reached or `TESTTORRENT_URL` is not set, every test runs and the last line ends with `not shared`.

When every test passed, in this run or an earlier one, pytest exits with code 0. When any test failed, in this run or an earlier one, pytest exits with code 1. When nothing is left to run, pytest exits with code 0 and does not report that no tests ran.

To run everything regardless of earlier answers: `pytest --testtorrent-peers 16 --testtorrent-again`. When pytest is run with `--testtorrent-again`, every test runs whatever was answered before, and the next run reports the new answers.

## How it works

Everything the plugin does is a question with an answer. An answer is stored under the hash of the question and of the content of exactly what was consumed to compute it.

| Question | Answer |
|---|---|
| Split a file | the names inside it, each with its own digest |
| Bind a name | the present value, as a keyed digest, of an environment name, a package or a left-out file, or its absence |
| Import a module | what running its top-level code consumed |
| Discover a file | every test it contains |
| Set up a fixture | passed or failed, and what set-up consumed |
| Call a test | passed, failed or skipped |
| Clean up a fixture | passed or failed |
| Test | the verdict, composed by the server from its call and the set-ups and clean-ups of every fixture it requested |

A dependency is a name (a function, config key, file or directory in your files, or an environment name, a package or a left-out file, or the absence of one) or another question's answer. A test never copies what a module or a fixture read. It points at their answers, so four thousand tests share one.

Your directory is a root: a tree of its paths bound to their content, as they are on disk. What `testtorrent_exclude` names and virtual environments are [left out](docs/graph.md#names-and-content): the root holds their names, and a test that reads one binds it. No version control takes part. Two pull requests share everything they have in common.

The CI of the line you keep also sets one variable, so that the server keeps that line's current graph however rarely it runs:

```sh
export TESTTORRENT_KEEP=main
```

Storage is the server's: it keeps what open runs, runs closed in the last 14 days and the newest closed run of a kept line reach, and removes the rest on its own schedule ([retention](https://github.com/firebirdai/testmon-server/blob/feat/live-graph-answers/docs/retention.md), on the server's branch until it is merged).

The full design, its principles and what each forbids: [docs/graph.md](docs/graph.md). What is sent and when: [docs/conversation.md](docs/conversation.md). What each event costs: [docs/costs.md](docs/costs.md).

## Read the code

The code is laid out from the outside in. Start at the top of this list; each file says in its first lines which sentence of the docs it exists for.

```text
pyproject.toml         The package, the pytest entry point and the import contracts.
generate.sh            Rebuilds nodes/models/ and swarm/wire/ from the server's API document.
testtorrent/
  plugin.py            The only file pytest loads, and the only one that sees the run's options.
  revision.py          The root: every name on disk, with the content of what is not left out.
  run/                 What a person asked for.
    shared.py          One shared run from open to end: ask what is left, publish each answer, end.
    peers.py           --testtorrent-peers N: start N peers; each takes work that is left until none is.
    binds.py           Ask the bind question for every name this run must bind, as the plan lists them.
    names.py           What this run holds for a name: read from the root, absent from it, or bound.
    fixtures.py        What a test requires, and what is published when its phases have run.
    summary.py         What the terminal says: ran, answered earlier, not shared, what it cost; the exit code.
    why.py             --testtorrent-why <test id>: what a test consumed, and who answered it.
  nodes/               What a node is, for every part of the code.
    models/            The node types, generated from the schemas of the server's API document. Never edited.
    name.py            A node's name, the SHA-256 of its canonical JSON; the input and group every part builds.
  questions/           One file per question in the table above. Each is handed its parameters and nothing else.
    split.py
    bind.py            A name the root cannot answer: env, package, a left-out file or a path under a left-out directory.
    imports.py
    discover.py
    set_up.py
    call.py            Also what the call requested while it ran.
    clean_up.py        Also covers: the calls it judged.
    test.py
  observe/             How consumption is seen.
    scope.py           One recording scope per question, and answer(question, scope, value): the only way to make an answer.
    reads.py           The events that are reads: files, listings, environment names, packages, config keys, executed names, imports.
    memo.py            The functools replacements that keep what a memoised value consumed.
    seams.py           What the parts ask of each other while an answer is made.
  swarm/               The other peers and the server.
    session.py         One run's conversation: pin, start, fetch, end.
    store.py           Three verbs: is this answered, publish this answer, what is left.
    feed.py            The live stream of peers' starts and answers.
    wire/              The routes of the server's run API, generated from its API document. It defines no types. Never edited.
tests/                 One file per section of the docs. Every test is a sentence from that section, runs the real
                       command against a real server, and checks only what a person sees.
  compose.yaml         A real server from the server checkout, a fresh store and the tests.
  Dockerfile           The test environment: the tests without the plugin, their `pytest` with it.
  conftest.py          A temporary directory, the real `pytest` command and the server.
  support_a.py         What the tests of observation and granularity share.
  support_b.py         What the tests of fixtures share.
  support_integrator.py  A relay that has the server refuse one request.
  support_c.py         What the tests of peers share.
  support_proxy.py     A forwarder between the client and the server that can break.
  test_the_promise.py
  test_use_it.py
  test_principles.py
  test_names_and_content.py
  test_questions.py
  test_what_the_shape_buys.py
  test_fixtures.py
  test_conversation.py
  test_counterexamples.py
  test_costs.py
  test_limits_of_observation.py
  test_what_is_kept.py
```

Rules the layout enforces, checked by import contracts:

- Everything may import `nodes/`, and `nodes/` imports nothing else of the plugin. `nodes/models/` holds the only node types: the wire uses them, and nothing renames them.
- `questions/` imports `observe/` and `nodes/` and nothing else, and no question imports another. It cannot see the server.
- `observe/`, `swarm/` and `revision.py` import no other part of the plugin than `nodes/`.
- Only `swarm/` imports `swarm/wire/`.
- No test imports anything under `testtorrent/`.

Rules no import contract can check:

- All pytest hooks are in `plugin.py`. A hook calls a question with plain values (a path, a fixture's name, a test's id, an outcome) and the open scope.
- Only `plugin.py` and `run/` read the run's options (`config.option`, `-m`, `-k`, `--deselect`, ini). A question never receives a config object.

The two generated parts are rebuilt by one command, `./generate.sh`, from the server's API document, in the checkout named by `TESTMON_SERVER`. One deviation from the generator's documented use: `generate.sh` overrides two of its templates (where `api_client.mustache` looks models up, and the imports in `api.mustache`), because the generator only puts a client's models inside the client, and the node types have one definition, in `nodes/models/`, which the wire must use. It also rewrites each `const` of the document to the one-value `enum` that means the same, because the generator drops `const` and then cannot tell the branches of a `oneOf` apart. The import contracts are checked by:

```sh
docker run --rm -v "$PWD":/w:ro -w /tmp python:3.12-slim sh -c 'cp -R /w/pyproject.toml /w/testtorrent /w/tests . && pip install -q import-linter==2.5.2 && PYTHONPATH=. lint-imports'
```

The tests run in containers against a server built from the server checkout, with a store that lasts one test session:

```sh
export TESTMON_SERVER=/path/to/testmon-server
docker compose -f tests/compose.yaml run --rm --build tests
docker compose -f tests/compose.yaml down --volumes
```

## Check the docs

Four standard tools, each in a container, from the top of the repository. The server's repository is private, so the links to its retention and conversation pages and the examples' schemas are checked against its checkout, named by `TESTMON_SERVER`.

```sh
docker run --rm -v "$PWD":/docs -w /docs python:3.12-slim sh -c 'pip install -q mkdocs-material==9.6.14 "mkdocstrings[python]==0.29.1" mkdocs-include-markdown-plugin==7.1.6 && mkdocs build --strict'
docker run --rm -v "$PWD":/workdir davidanson/markdownlint-cli2:v0.18.1 "**/*.md"
docker run --rm -v "$PWD":/input -v "${TESTMON_SERVER:-$PWD/../testmon-server}/docs":/server-docs:ro -w /input lycheeverse/lychee:0.25.0 --offline --include-fragments --remap 'https://github.com/firebirdai/testmon-server/blob/feat/live-graph-answers/docs/retention.md file:///server-docs/retention.md' --remap 'https://github.com/firebirdai/testmon-server/blob/feat/live-graph-answers/docs/proof-api.md file:///server-docs/proof-api.md' README.md docs
docker run --rm -v "$PWD/docs/examples":/examples:ro -v "${TESTMON_SERVER:-$PWD/../testmon-server}/browser/openapi":/api:ro -w /tmp python:3.12-slim sh -c 'pip install -q check-jsonschema==0.33.0 && for d in /examples/*/*/; do n=$(basename $d); r="{\"\$ref\": \"file:///api/openapi.json#/components/schemas/$n\"}"; case $d in */many/*) r="{\"type\": \"array\", \"items\": $r}";; esac; echo "$r" > $n.json; check-jsonschema --schemafile $n.json $d*.json || exit 1; done'
```
