import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

import pytest

from testmon import proof_events, proof_runner


@pytest.mark.parametrize("repair_passed", [True, False])
@pytest.mark.parametrize("primary_failed", [True, False])
@pytest.mark.parametrize("file_recipe", [True, False])
def test_repairs_only_invalidated_nodes_and_preserves_both_reports(
    tmp_path, repair_passed, primary_failed, file_recipe, capsys
):
    case = "test_sample.py::test_repair"
    manifest = tmp_path / "manifest.json"
    entries = (
        {
            "test_sample.py": {
                "scope": "test",
                "recipe": "fixture",
                "revision": "test",
                "inputs": [],
            }
        }
        if file_recipe
        else {case: {"classname": "test_sample", "name": "test_repair"}}
    )
    manifest.write_text(json.dumps(entries))
    receipt = tmp_path / "proof.json"
    junit = tmp_path / "junit.xml"

    def run(command, *, env, check):
        output = command[-1].split("=", 1)[1]
        if "TESTMON_V2_PROOF_REPAIR" not in env:
            with open(env["TESTMON_V2_PROOF_RECEIPT"], "w") as file:
                json.dump(
                    {
                        "invalidated": [case],
                        "reused": [],
                        "initial_lookup_seconds": 0.2,
                        "dispatch_reuse": {"initial_lookup": 0, "after_lookup": 0},
                        "file_dispatch_reuse": {
                            "collected": 2,
                            "initial_lookup": 0,
                            "after_lookup": 0,
                        },
                    },
                    file,
                )
            outcome = "<failure/>" if primary_failed else ""
            xml = f'<testsuites><testsuite><testcase classname="test_sample" name="test_other">{outcome}</testcase></testsuite></testsuites>'
        else:
            assert json.loads(env["TESTMON_V2_PROOF_REPAIR"]) == [case]
            assert "TESTMON_V2_PROOF_MANIFEST" not in env
            assert "--testmon-nocollect" in command
            status = "" if repair_passed else "<skipped/>"
            xml = f'<testsuites><testsuite><testcase classname="test_sample" name="test_repair">{status}</testcase></testsuite></testsuites>'
        with open(output, "w") as file:
            file.write(xml)
        return SimpleNamespace(returncode=int("TESTMON_V2_PROOF_REPAIR" not in env))

    env = {
        "TESTMON_V2_PROOF_MANIFEST": str(manifest),
        "TESTMON_V2_PROOF_RECEIPT": str(receipt),
    }
    with patch.dict(os.environ, env), patch.object(proof_runner.subprocess, "run", run):
        status = proof_runner.run(["-n", "16", "--dist", "loadfile"], junit)
    assert status == int(primary_failed or not repair_passed)
    names = [case.get("name") for case in ElementTree.parse(junit).iter("testcase")]
    assert names == ["test_other", "test_repair"]
    assert json.loads(receipt.read_text())["repaired"] == (
        [case] if repair_passed else []
    )
    prefix, payload = capsys.readouterr().out.strip().split(" ", 1)
    assert prefix == "ci_testmon_proof_usage"
    assert json.loads(payload) == {
        "initial_lookup": 0,
        "after_lookup": 0,
        "files_collected": 2,
        "files_reused_initial_lookup": 0,
        "files_reused_after_lookup": 0,
        "initial_lookup_seconds": 0.2,
        "invalidated": 1,
        "repaired": int(repair_passed),
        "exit_code": int(primary_failed or not repair_passed),
    }


def test_primary_test_failure_is_not_retried(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(tmp_path / "manifest.json"))
    monkeypatch.delenv("TESTMON_V2_PROOF_RECEIPT", raising=False)
    calls = []

    def run(command, *, env, check):
        calls.append(command)
        with open(env["TESTMON_V2_PROOF_RECEIPT"], "w") as file:
            json.dump({"invalidated": []}, file)
        return SimpleNamespace(returncode=1)

    monkeypatch.setattr(proof_runner.subprocess, "run", run)
    assert proof_runner.run([], tmp_path / "junit.xml") == 1
    assert len(calls) == 1


def test_proof_withdrawn_during_repair_is_also_rerun(tmp_path, monkeypatch):
    first, second, stable = [
        "test_sample.py::" + name for name in ("test_a", "test_b", "test_c")
    ]
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                node: {
                    "classname": "test_sample",
                    "name": node.split("::")[1],
                    "fact": node,
                }
                for node in (first, second, stable)
            }
        )
    )
    monkeypatch.setenv("TESTMON_V2_PROOF_MANIFEST", str(manifest))
    monkeypatch.setenv("TESTMON_V2_PROOF_SOURCE", "published")
    monkeypatch.setenv("TESTMON_V2_PROOF_URL", "https://example.test")
    monkeypatch.setenv("TMNET_API_KEY", "fixture")
    monkeypatch.delenv("TESTMON_V2_PROOF_RECEIPT", raising=False)
    calls = []
    lookups = []

    def run(command, *, env, check):
        target = command[-1].split("=", 1)[1]
        if "TESTMON_V2_PROOF_REPAIR" not in env:
            with open(env["TESTMON_V2_PROOF_RECEIPT"], "w") as receipt:
                json.dump(
                    {
                        "invalidated": [first],
                        "reused": [second, stable],
                        "fingerprints": {second: "b", stable: "c"},
                    },
                    receipt,
                )
            Path(target).write_text("<testsuites><testsuite/></testsuites>")
            return SimpleNamespace(returncode=1)

        nodes = json.loads(env["TESTMON_V2_PROOF_REPAIR"])
        calls.append(nodes)
        case = nodes[0].split("::")[1]
        Path(target).write_text(
            f'<testsuites><testsuite><testcase classname="test_sample" name="{case}"/></testsuite></testsuites>'
        )
        return SimpleNamespace(returncode=0)

    def lookup(self, operation, payload):
        assert operation == "lookup"
        facts = [spec["fact"] for spec in payload["manifests"]]
        lookups.append(facts)
        assert calls
        return [
            {"fingerprint": "c", "evidence": {"state": "passed"}}
            if fact == stable
            else {"fingerprint": "b", "evidence": None}
            for fact in facts
        ]

    monkeypatch.setattr(proof_runner.subprocess, "run", run)
    monkeypatch.setattr(proof_events.ProofEvents, "call", lookup)
    assert proof_runner.run([], tmp_path / "junit.xml") == 0
    assert calls == [[first], [second]]
    assert lookups == [[second, stable], [stable]]
