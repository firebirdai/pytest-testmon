"""A fresh copy of proved tests moves little data."""

import subprocess
import sys
import time

from test_schedule import fresh, many


def modules(project, count):
    """A test file that loads `count` modules, none of which runs a function in a test."""
    (project.root / "pkg").mkdir()
    (project.root / "pkg/__init__.py").write_text("")
    for i in range(count):
        (project.root / f"pkg/module_{i:04}.py").write_text(f"X = {i}\n")
    project.write(hub="".join(f"import pkg.module_{i:04}\n" for i in range(count)))


def test_16_a_fresh_copy_of_240_proved_tests_moves_under_5_mb_and_is_within_3_seconds_of_plain(project, store, tmp_path):
    modules(project, 500)
    project.write(test_a=many(240, head="import hub\nimport lib\n"))
    project.run()
    other = fresh(project, tmp_path, "b")
    started = time.monotonic()
    result = other.run("test_a.py")  # named: fetched test by test, and the report counts the bytes
    proved = time.monotonic() - started
    plain = {k: v for k, v in project.env.items() if k != "TESTTORRENT_STORE"}
    started = time.monotonic()
    subprocess.run([sys.executable, "-m", "pytest", "-rA"], cwd=other.root, env=plain, check=True, capture_output=True)
    assert (result.executed, result.proved) == (0, 240), result.out
    moved = int(result.out.split(" bytes")[0].rsplit(" ", 1)[1])
    assert moved < 5_000_000 and proved <= time.monotonic() - started + 3, (moved, proved)
    # the whole job, unnamed: the collection decision leaves the file out, and its traffic is the job's
    result = fresh(project, tmp_path, "c").run()
    assert result.uncollected() == (1, 240), result.out
    moved = int(result.out.split(" bytes")[0].rsplit(" ", 1)[1])
    assert 0 < moved < 5_000_000, moved
