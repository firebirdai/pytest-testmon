#!/usr/bin/env bash
# The tests on Linux with a file trace, on each supported Python.
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
for python in 3.11 3.12; do
    docker build -q --build-arg PYTHON=$python -t testtorrent-prover:$python "$here/tests" >/dev/null
    docker run --rm --cap-add SYS_PTRACE -e PYTHONPATH=/src -e PYTHONDONTWRITEBYTECODE=1 \
        -v "$here:/src:ro" -w /src testtorrent-prover:$python python -m pytest -q -p no:cacheprovider tests
done
