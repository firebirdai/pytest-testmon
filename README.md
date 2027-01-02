# TestTorrent

A pytest plugin that lets CI jobs share proofs while they run: a job skips a test that another job already proved on the
same inputs, and jobs running together split the work. Selection is [pytest-testmon](https://testmon.org) 2.4.3b4, used
unmodified from PyPI. The plugin talks to a proof server, which is not in this repository.

## Install and switch on

```bash
pip install "testtorrent @ git+https://github.com/firebirdai/pytest-testmon.git@<sha>"
export TESTTORRENT_STORE=http://store.example:8080
export TESTTORRENT_API_KEY_FILE=/path/to/key-file
testtorrent-job --junit-xml='<dir>/junit-{pass}.xml' <pytest args>   # in CI; {pass} is the pass number
```

Without `TESTTORRENT_STORE` the plugin registers nothing and pytest behaves as without it.

## Check a change locally

GitHub Actions is disabled for this repository, so nothing runs on a pull request. Run both of these, with
[uv](https://docs.astral.sh/uv/), from the repository root (the second also needs `npx`):

```bash
unset TESTTORRENT_STORE
uv venv --python 3.12 /tmp/testtorrent-venv
VIRTUAL_ENV=/tmp/testtorrent-venv uv pip install -e . pytest==9.0.3 pytest-xdist==3.8.0
/tmp/testtorrent-venv/bin/python -m pytest -p no:cacheprovider tests -q
DOCS_VENV=/tmp/testtorrent-docs-venv ./docs.sh
```

One test (`tests/proof`) needs a server binary and a database, and is skipped without them.

`./docs.sh` writes the documentation to `site/index.html`: start page, unit reference, design pages, where to change
what, every behaviour sentence with its test, and the limits.

## Limits

Data files are not tracked, as in testmon. The rest are listed in [docs/limits.md](docs/limits.md).
