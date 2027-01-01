"""Two runs of the same tests at once should share the work between them.

What a run can take from another is what the other has published. Nothing holds a
run's leasing or execution back to what it has published, so tests run ahead of
publication, and the faster the tests the more both runs repeat.
"""

import shutil
import subprocess
import sys
import time

import pytest

from testmon.scheduling.scheduler import HORIZON

pytest_plugins = ("pytester", "tests.graph_project")

FILES = 300
TESTS = 10
SUITE = FILES * TESTS
PROGRESS = SUITE // 10

# A test can only run twice if both runs lease it before either publishes it. A run
# that held at most HORIZON cases it had not published would bound the repeats.
SIMULTANEOUS_BOUND = SUITE + 2 * HORIZON


def bodies_of_two_runs(project, *, progress):
    """Start a second run once the first has run `progress` bodies; count both."""
    for number in range(FILES):
        project.write(
            f"test_{number:02}.py",
            "import time\n"
            + "".join(
                f"def test_{i}():\n    record()\n    time.sleep(0.01)\n"
                for i in range(TESTS)
            ),
        )
    subprocess.run(["git", "init", "-q"], cwd=project.root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=project.root, check=True)
    other = project.root.parent / "other"
    shutil.copytree(project.root, other)

    command = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q"]
    command += ["--tmnet", "--tmnet-transport=v2", "-n", "4"]

    def start(root):
        return subprocess.Popen(command, cwd=root, stdout=subprocess.DEVNULL)

    def bodies():
        # Both checkouts record to the same marker, so this counts both runs'.
        marker = project.marker
        return len(marker.read_text().split()) if marker.exists() else 0

    first = start(project.root)
    deadline = time.monotonic() + 120
    while bodies() < progress:
        assert first.poll() is None and time.monotonic() < deadline
        time.sleep(0.05)
    second = start(other)
    assert first.poll() is None, "the runs did not overlap"

    # The timeout only stops a hung run; how long they take is not the subject.
    assert [run.wait(timeout=600) for run in (first, second)] == [0, 0]
    print(f"{bodies()} bodies for {SUITE} tests")
    return bodies()


def test_a_run_that_starts_during_another_does_not_repeat_it_all(project):
    assert SUITE <= bodies_of_two_runs(project, progress=PROGRESS) < 2 * SUITE


@pytest.mark.xfail(
    strict=True,
    reason="A run reuses only what the other has published: against the stand-in "
    "two runs started together ran 5156 to 6000 bodies for 3000 tests; against an "
    "API 1.9.0 server, 5667 with 10 ms bodies and 4556 with 100 ms bodies",
)
def test_runs_started_together_repeat_only_what_is_leased_ahead(project):
    assert SUITE <= bodies_of_two_runs(project, progress=0) <= SIMULTANEOUS_BOUND
