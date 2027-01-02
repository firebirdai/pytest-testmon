"""Sentence N1 of docs/design/processes.md: a process a test starts does not take part in the job."""

import json

import pytest

INNER = """import json, os

def test_inner():
    names = sorted(k for k in os.environ if k.startswith("TESTTORRENT_"))
    open("names.json", "w").write(json.dumps(names))
"""

OUTER = """import subprocess, sys

def test_outer():
    done = subprocess.run([sys.executable, "-m", "pytest", "-rA", "-p", "no:cacheprovider"], cwd=%r,
                          capture_output=True, text=True)
    open(%r, "w").write(done.stdout + done.stderr)
    assert done.returncode == 0
"""


@pytest.mark.parametrize("args", [(), ("-n", "2")], ids=["one-process", "two-workers"])
def test_n1_a_process_started_by_a_test_sees_none_of_the_jobs_settings(project, store, tmp_path, args):
    inner, output = tmp_path / "inner", tmp_path / "child.out"
    inner.mkdir()
    (inner / "test_inner.py").write_text(INNER)
    project.write(test_child=OUTER % (str(inner), str(output)))
    result = project.run(*args, TESTTORRENT_JOB="the-job", TESTTORRENT_CLAIM_SECONDS="60")
    assert result.code == 0, result.out
    assert (result.executed, result.proved) == (3, 0), result.out  # the job itself still runs with the plugin
    assert json.loads((inner / "names.json").read_text()) == []
    child = output.read_text()
    assert "1 passed" in child and "testtorrent: job=" not in child and " testtorrent ===" not in child, child
    assert "test_inner" not in json.dumps([body for _, body, _ in store.requests])
    claims = [body["ttl_seconds"] for path, body, _ in store.requests if path == "/claim" and body["ttl_seconds"]]
    assert claims and set(claims) == {60} and {body.get("holder", body.get("job")) for _, body, _ in store.requests} - {None} == {"the-job"}  # claim, publish
