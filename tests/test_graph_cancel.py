"""An answer that arrives cancels the start that was waiting for it."""

import os
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep

import pytest

pytest_plugins = ("pytester", "tests.graph_project")

SOURCE = """
import os
import time

def note(name):
    with open(os.environ["MARK"], "a") as stream:
        stream.write(name + "\\n")

def test_hold():
    note("hold")
    time.sleep(float(os.environ.get("HOLD", "0")))

def test_next():
    note("next")

def test_third():
    note("third")

def test_shared():
    note("shared")
"""


def noted(path):
    return path.read_text().split() if path.exists() else []


class Peer:
    """Another run of the same checkout, started once this one is under way."""

    def __init__(self, project, mine, target):
        self.root, self.mine, self.target = project.root, mine, target
        self.mark = project.marker.with_suffix(".peer")
        self.code = None
        self.thread = Thread(target=self.run)
        self.thread.start()

    def run(self):
        end = monotonic() + 30
        while "hold" not in noted(self.mine) and monotonic() < end:
            sleep(0.02)
        self.code = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:cacheprovider",
                "-q",
                "--tmnet",
                "--tmnet-transport=v2",
                "--testmon-forceselect",
                "--log-cli-level=INFO",
                "-k",
                self.target,
            ],
            cwd=self.root,
            env={**os.environ, "MARK": str(self.mark), "HOLD": "0"},
            capture_output=True,
        ).returncode


def start(project, monkeypatch, hold):
    mine = project.marker.with_suffix(".mine")
    monkeypatch.setenv("MARK", str(mine))
    monkeypatch.setenv("HOLD", str(hold))
    project.write("test_x.py", SOURCE)
    project.service.streams = True
    return mine


@pytest.mark.parametrize(
    "workers",
    [("-n", "0"), ("-n", "1"), ("-n", "1", "--dist", "loadfile")],
    ids=["in-process", "worker", "loadfile"],
)
def test_a_peers_answer_cancels_a_start_that_has_not_happened(
    project, monkeypatch, workers
):
    mine = start(project, monkeypatch, 4)
    peer = Peer(project, mine, "shared")

    code, _ran = project.run(*workers)

    peer.thread.join()
    assert (code, peer.code) == (0, 0)
    assert noted(peer.mark) == ["shared"]
    assert noted(mine) == ["hold", "next", "third"]


def test_a_free_worker_starts_what_a_peer_has_only_started(project, monkeypatch):
    mine = start(project, monkeypatch, 3)
    peer = Peer(project, mine, "hold")
    monkeypatch.setenv("HOLD", "3")

    code, _ran = project.run()

    peer.thread.join()
    # Neither waits for the other, and the second answer is no failure.
    assert (code, peer.code) == (0, 0)
    assert noted(mine)[0] == "hold" and noted(peer.mark) == ["hold"]


@pytest.mark.parametrize("workers", [("-n", "0"), ("-n", "1")])
def test_a_test_already_named_next_runs_and_repeats_the_answer(
    project, monkeypatch, workers
):
    mine = start(project, monkeypatch, 4)
    peer = Peer(project, mine, "next")

    code, _ran = project.run(*workers)

    peer.thread.join()
    assert (code, peer.code) == (0, 0)
    assert noted(mine)[:2] == ["hold", "next"]


@pytest.mark.parametrize("workers", [("-n", "0"), ("-n", "1")])
def test_a_body_answered_while_its_test_stays_open_runs_and_passes(
    project, monkeypatch, workers
):
    mine = start(project, monkeypatch, 4)
    project.service.holds_aggregates = True
    peer = Peer(project, mine, "shared")

    code, _ran = project.run(*workers)

    peer.thread.join()
    assert (code, peer.code) == (0, 0)
    assert noted(mine) == ["hold", "next", "third", "shared"]
