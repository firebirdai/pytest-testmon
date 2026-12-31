"""Verify native advisory start order and expiry with an ordinary xdist worker."""

import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from testmon.plan import Plan
from testmon.graph import paged_group
from testmon.run_api import RunAPI
from testmon.http import ApiSession

WATCH_PROBE = """import json
import os
import time
from pathlib import Path

import pytest


@pytest.hookimpl(trylast=True)
def pytest_sessionstart(session):
    if hasattr(session.config, "workerinput") or "PROBE_WATCH" not in os.environ:
        return
    probe = Path(os.environ["PROBE_WATCH"])
    run = session.config.pluginmanager.get_plugin("testmon-graph-controller").run
    (probe / "ready").write_text(json.dumps({
        "run": run.id, "input": run.inputs.root.id, "environment": run.environment,
    }))
    deadline = time.monotonic() + 55
    while not (probe / "continue").is_file():
        with run.plan._lock:
            if run.plan._activity:
                (probe / "activity").write_text(json.dumps(run.plan._activity))
        if time.monotonic() >= deadline:
            pytest.exit("native activity control did not finish", returncode=1)
        time.sleep(0.05)
"""


def wait_json(path: Path, child: subprocess.Popen, timeout: float = 15):
    end = time.monotonic() + timeout
    while time.monotonic() < end and child.poll() is None:
        try:
            return json.loads(path.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            time.sleep(0.05)
    raise AssertionError(f"controller did not produce {path.name}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True, type=Path)
    parser.add_argument("--logs", type=Path)
    args = parser.parse_args()
    if args.logs:
        args.logs.mkdir(parents=True, exist_ok=True)
    key = args.api_key_file.read_text().strip()
    repo = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="testmon-native-activity-") as temp:
        fixture = Path(temp)
        checkout = fixture / "checkout"
        checkout.mkdir()
        (fixture / "activity_probe.py").write_text(WATCH_PROBE)
        (checkout / "pytest.ini").write_text(f"[pytest]\ntmnet_url = {args.url}\n")
        (checkout / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
        outside = fixture / "outside"
        outside.write_text("ready")
        marker = fixture / "physical"
        for label in ("a", "b"):
            (checkout / f"test_{label}.py").write_text(
                "from pathlib import Path\n\n"
                f"def test_{label}():\n"
                f"    assert Path({str(outside)!r}).read_text() == 'ready'\n"
                f"    with Path({str(marker)!r}).open('a') as event:\n"
                f"        event.write({label!r} + '\\n')\n"
            )
        subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
        subprocess.run(["git", "add", "."], cwd=checkout, check=True)
        command = [
            sys.executable,
            "-m",
            "pytest",
            "-n1",
            "--dist=loadfile",
            # Without a hint this seed leaves test_a first.
            "--testmon-order-seed=0",
            "-p",
            "activity_probe",
            "--tmnet",
            "--tmnet-transport=v2",
            "--log-cli-level=DEBUG",
            "-q",
        ]
        env = {
            **os.environ,
            "TMNET_API_KEY": key,
            "PYTHONPATH": os.pathsep.join(map(str, (repo, fixture))),
        }
        receipt = {}
        with closing(ApiSession(args.url, key, 10)) as session:
            seed = subprocess.run(
                command, cwd=checkout, env=env, capture_output=True, text=True
            )
            if args.logs:
                (args.logs / "seed.log").write_text(seed.stdout + seed.stderr)
            assert seed.returncode == 0, seed.stdout + seed.stderr
            assert marker.read_text().splitlines() == ["a", "b"]
            for label, expire in (("overlap", False), ("expired", True)):
                marker.unlink()
                location = fixture / label
                location.mkdir()
                path = (args.logs or fixture) / f"{label}.log"
                with (
                    path.open("w") as log,
                    subprocess.Popen(
                        command,
                        cwd=checkout,
                        env={**env, "PROBE_WATCH": str(location)},
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        text=True,
                    ) as child,
                ):
                    peer = None
                    try:
                        active = wait_json(location / "ready", child)
                        parent = RunAPI(session, active["run"])
                        plan = Plan(active["input"])
                        plan.refresh(parent)
                        objects = parent.exchange((), {}, want=tuple(plan.fragments))
                        question = next(
                            node.id
                            for node in objects.values()
                            if node.object["value"].get("phase") == "body"
                            and node.object["value"]["parameters"].get("case")
                            == "test_a.py::test_a"
                        )
                        peer = RunAPI(session, str(uuid4()))
                        goals = paged_group("goals", [("main", question)])
                        peer.open(active["input"], goals[-1].id, active["environment"])
                        peer.exchange(
                            (active["input"], goals[-1].id),
                            {node.id: node for node in goals},
                        )
                        started = peer.reserve(
                            1, [{"attempt": str(uuid4()), "question": question}]
                        )
                        assert started.data[0]["disposition"] == "start", started
                        hint = wait_json(location / "activity", child)
                        expires = hint[question]
                        if expire:
                            while time.time() <= expires:
                                time.sleep(min(0.25, max(0, expires - time.time())))
                        released = time.time()
                        (location / "continue").touch()
                        assert child.wait(timeout=25) == 0, path.read_text()
                        order = marker.read_text().splitlines()
                        assert order == (["a", "b"] if expire else ["b", "a"]), order
                        receipt[label] = {
                            "parent": active["run"],
                            "peer": peer.run,
                            "question": question,
                            "expiresAtEpoch": expires,
                            "releasedEpoch": released,
                            "physicalOrder": order,
                        }
                    finally:
                        (location / "continue").touch()
                        if child.poll() is None:
                            child.terminate()
                        if peer is not None:
                            peer.cancel()
        print(json.dumps(receipt, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
