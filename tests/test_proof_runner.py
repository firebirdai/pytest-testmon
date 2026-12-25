import json
import os
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree

import pytest

from testmon import proof_runner


@pytest.mark.parametrize("repair_passed", [True, False])
def test_repairs_only_invalidated_nodes_and_preserves_both_reports(
    tmp_path, repair_passed
):
    case = "test_sample.py::test_repair"
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({case: {"classname": "test_sample", "name": "test_repair"}})
    )
    receipt = tmp_path / "proof.json"
    junit = tmp_path / "junit.xml"

    def run(command, *, env, check):
        output = command[-1].split("=", 1)[1]
        if "TESTMON_V2_PROOF_REPAIR" not in env:
            with open(env["TESTMON_V2_PROOF_RECEIPT"], "w") as file:
                json.dump({"invalidated": [case], "reused": []}, file)
            xml = '<testsuites><testsuite><testcase classname="test_sample" name="test_other"/></testsuite></testsuites>'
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
    assert status == int(not repair_passed)
    names = [case.get("name") for case in ElementTree.parse(junit).iter("testcase")]
    assert names == ["test_other", "test_repair"]
    assert json.loads(receipt.read_text())["repaired"] == (
        [case] if repair_passed else []
    )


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
