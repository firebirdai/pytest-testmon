# testtorrent: start here

`testtorrent` is a pytest plugin that lets CI jobs share proofs while they run.
A job skips a test that another job already proved on the same inputs.
Jobs running at the same time each take the test files in their own order and [claim](claims.html) each test before running it, so they split the work without a coordinator.

[Unit reference](units.html) · Design: [how a proof is decided](proof.html), [how jobs split work](split.html), [claims](claims.html), [how collection is skipped](collection.html) · [Where to change](where-to-change.html) · [Sentences and their tests](sentences.html) · [Limits](limits.html)

## Install

Install the package into the environment that runs your tests (Python 3.11 or 3.12). pytest finds the plugin by itself; the project under test needs no code.

```bash
pip install "testtorrent @ git+https://github.com/firebirdai/pytest-testmon.git@<sha>"
```

## Switch on

| Variable | Read by | Meaning |
|---|---|---|
| `TESTTORRENT_STORE` | `schedule/plugin.py` | Address of the proof store. **Unset or empty: the plugin registers nothing** and pytest behaves as without it. |
| `TESTTORRENT_API_KEY_FILE` | `schedule/plugin.py` | Path of a file holding the store key, sent as `X-Api-Key`. Missing or unreadable: the store refuses and every test runs. |
| `TESTTORRENT_JOB` | `schedule/plugin.py` | Optional job name. It seeds this job's file order and names it as the holder of its claims. Unset: a random name, new for each pytest process. |
| `TESTTORRENT_CLAIM_SECONDS` | `schedule/plugin.py` | Optional, a whole number of seconds: how long a claim lasts if its job never releases it. Default 600. |

```bash
TESTTORRENT_STORE=http://store.example:8080 TESTTORRENT_API_KEY_FILE=/run/secrets/testtorrent TESTTORRENT_JOB=$CI_JOB_ID testtorrent-job -n 4
```

## How a CI job should run

Run the job command, not plain `pytest`. It takes pytest's own arguments; the two forms are the same.

```bash
testtorrent-job <pytest args>
python -m testtorrent.job <pytest args>
```

In its arguments the text `{pass}` is replaced by the number of the pass, starting at 1. In CI, name report files with it, or each pass overwrites the last one's:

```bash
testtorrent-job --junit-xml='reports/junit-{pass}.xml'
```

It runs one **pass** (an ordinary pytest run in a new process). While a pass exits **75**, it runs another. It ends with the exit code of the first pass that does not exit 75.

**Exit code 75 from `pytest` run by hand** means: nothing failed in this pass, but some tests were held by other jobs and were not run here. It is not a pass or a failure of your code yet. Run again, or use `testtorrent-job`. A pass with a failure exits with pytest's own code, whether or not tests were held.

## Run the tests

From the repository root. The environment installs **this tree** (editable), so the tests load the code you are editing.

```bash
unset TESTTORRENT_STORE
uv venv --python 3.12 /tmp/testtorrent-venv
VIRTUAL_ENV=/tmp/testtorrent-venv uv pip install -e . pytest==9.0.3 pytest-xdist==3.8.0
/tmp/testtorrent-venv/bin/python -c 'import testtorrent; print(testtorrent.__file__)'
/tmp/testtorrent-venv/bin/python -m pytest -p no:cacheprovider tests -q
```

- The printed path must be inside the tree you are editing.
- **Trap:** if an environment has an editable install of another copy, a relative `PYTHONPATH=src` does not protect you: the tests start pytest in temporary directories, where `src` points at nothing, so the other copy is loaded. Install this tree as above, or give an absolute `PYTHONPATH=$PWD/src`, and check the path with the command above.
- `tests/schedule` takes about two minutes; run one directory while you work on it.
- `tests/proof` skips unless `TESTTORRENT_SERVER_BINARY` names a server binary and Fluree listens on `127.0.0.1:18931`. The server is not in this repository.

### Test fixtures (`tests/schedule/conftest.py`)

| Fixture | What it gives a test |
|---|---|
| `store` | A fake proof store on localhost that follows the contract. Read what was sent: `requests`, `proofs()`, `count(path)`, `moved` (bytes). Steer it: `verdicts`, `records`, `shared`, `claims` (who holds what), `override`, `script` (one answer per ask), `fail` (fail the next N calls), `broken` (paths that fail), `on_request`. |
| `project` | A throwaway project holding `lib.py` (`one`, `two`) and `test_a.py` (two tests), already pointed at `store`. `write(name=text)` writes `name.py`; `run(*args, **env)` runs pytest in a subprocess and returns `code`, `out`, `executed`, `proved`, `asks`, `publishes`, `reason(test)`, `counts()`, `uncollected()`; `start(...)` returns the process without waiting. |

## What one job prints

A `testtorrent` section at the end of the run:
The first line of the output, also under `-q`, is `testtorrent: job=<name> file-order-seed=<name>`. Give that name as `TESTTORRENT_JOB` to get the same file order again.

```text
testtorrent
E executed, P by proof, A asks, B publishes, R records, N bytes, H held elsewhere
collection: files=F not-collected=K tests-proved-without-collecting=T decide-seconds=S store=ok|unreachable
swarm: unproved=U run-here=H proved-elsewhere=W store=ok|unreachable
<test id>: <reason>
```

| Number | Meaning |
|---|---|
| `E` executed | Tests that reached this job, had no proof and were not held. |
| `P` by proof | Tests skipped on a proof. pytest counts them as passed, so totals equal plain pytest's. |
| `H` held elsewhere | Tests left to another job that holds a claim on them. Not run in this pass. |
| `A`, `B`, `R` | Requests to the store: asks (claims and releases are counted here), publishes, record fetches, from every worker and from the collection decision. Failed calls count, so an unreachable store still shows some. |
| `N` | Bytes of request and response bodies of those calls, the collection decision's included. |
| `files` | Test files found under the directories given to pytest, by pytest's `python_files` and `norecursedirs`. A file named on the command line is not counted: pytest always collects it. |
| `not-collected` | Files never imported, because the file's collection and every test in it are proved. |
| `tests-proved-without-collecting` | Tests listed in those files. They are **not** in pytest's own counts. |
| `decide-seconds` | Time spent deciding which files to leave out. |
| `unproved` | Tests this worker reached and found without a passed answer: run here or held. |
| `run-here` | Of `unproved`: run by this worker. The rest were held by another job. |
| `proved-elsewhere` | Proved by the time this worker reached them, so skipped. Not part of `unproved`. |
| `store` | `unreachable` if any call failed. Tests without an answer are then run. |

Under `pytest -n`, there is one `swarm:` line per worker. The lines of the workers add up.

The reason after each test id is one of: `by proof`, `held elsewhere`, `answer failed` (or another non-passed answer), `store unreachable`, `unreadable record`, `changed`, `no record`.

### A real run

Printed by the build of this page: two tests, and a store address where nothing listens.

```text
