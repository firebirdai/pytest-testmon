"""Run pytest with one targeted repair when previously reused proofs are withdrawn."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree

from testmon.proof_events import create_events
from testmon.proof_manifest import expand_file_manifests


def case_identity(case: ElementTree.Element) -> tuple[str | None, str | None]:
    return case.get("classname"), case.get("name")


def combine_reports(
    first: Path, repair: Path, targets: set[tuple[str, str]]
) -> tuple[bool, bool]:
    document = ElementTree.parse(first)
    retry = ElementTree.parse(repair)
    for suite in document.getroot().iter("testsuite"):
        for case in suite.findall("testcase"):
            if case_identity(case) in targets and case.find("skipped") is not None:
                suite.remove(case)
                for counter in ("tests", "skipped"):
                    suite.set(counter, str(int(suite.get(counter, "0")) - 1))
    for suite in retry.getroot().iter("testsuite"):
        suite.set("name", "testmon proof repair")
        document.getroot().append(suite)
    document.write(first, encoding="utf-8", xml_declaration=True)
    cases = list(retry.iter("testcase"))
    repaired = (
        len(cases) == len(targets)
        and {case_identity(case) for case in cases} == targets
        and not any(
            case.find(outcome) is not None
            for case in cases
            for outcome in ("failure", "error", "skipped")
        )
    )
    failed = any(
        case.find(outcome) is not None
        for case in document.getroot().iter("testcase")
        for outcome in ("failure", "error")
    )
    return repaired, failed


def repair_proofs(command, env, junit, receipt, manifest, scratch) -> int:
    repair_env = {
        key: value
        for key, value in env.items()
        if key not in ("TESTMON_V2_PROOF_MANIFEST", "TESTMON_V2_PROOF_RECEIPT")
    }
    remaining = set(receipt["reused"])
    pending = receipt["invalidated"].copy()
    receipt["repaired"] = []
    repaired_junit = Path(scratch) / "repair.xml"
    events = None
    try:
        while pending:
            targets = {
                (manifest[node]["classname"], manifest[node]["name"])
                for node in pending
            }
            repair_env["TESTMON_V2_PROOF_REPAIR"] = json.dumps(pending)
            repaired_junit.unlink(missing_ok=True)
            result = subprocess.run(
                [
                    *command,
                    "--testmon-noselect",
                    "--testmon-nocollect",
                    f"--junitxml={repaired_junit}",
                ],
                env=repair_env,
                check=False,
            )
            repaired, failed = False, False
            if repaired_junit.is_file():
                repaired, failed = combine_reports(junit, repaired_junit, targets)
            if repaired and result.returncode == 0:
                receipt["repaired"].extend(pending)
            if result.returncode or not repaired or failed:
                return result.returncode or 1
            if not remaining:
                return 0
            if events is None:
                root = Path(receipt.get("checkout_root") or Path.cwd())
                events = create_events(env, manifest, root)
                events.owner = receipt.get("owner", events.owner)
                events.fingerprints = receipt["fingerprints"]
            events.reused = remaining
            pending = sorted(events.unverified_reuse())
            receipt["invalidated"].extend(pending)
            remaining.difference_update(pending)
            receipt["reused"] = sorted(remaining)
        return 0
    finally:
        if events is not None:
            events.publisher.shutdown(wait=True)


def run(args: list[str], junit: Path) -> int:
    env = dict(os.environ)
    destination = env.get("TESTMON_V2_PROOF_RECEIPT")
    manifest_path = Path(env["TESTMON_V2_PROOF_MANIFEST"])
    command = [sys.executable, "-m", "pytest", *args, "-p", "testmon.proof_events"]
    with TemporaryDirectory(prefix="testmon-proof-") as scratch:
        receipt_path = Path(scratch) / "proof.json"
        env["TESTMON_V2_PROOF_RECEIPT"] = str(receipt_path)
        initial = subprocess.run(
            [*command, f"--junitxml={junit}"], env=env, check=False
        )
        if not receipt_path.is_file():
            return initial.returncode or 1
        receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
        invalidated = receipt["invalidated"]
        code = initial.returncode
        if code == 1 and invalidated:
            manifest = expand_file_manifests(
                json.loads(manifest_path.read_text(encoding="utf-8")),
                [*receipt["reused"], *invalidated],
            )
            code = repair_proofs(command, env, junit, receipt, manifest, scratch)
        if destination:
            Path(destination).write_text(
                json.dumps(receipt, sort_keys=True), encoding="utf-8"
            )
        if "dispatch_reuse" in receipt:
            usage = {
                **receipt["dispatch_reuse"],
                "initial_lookup_seconds": receipt["initial_lookup_seconds"],
                "invalidated": len(invalidated),
                "repaired": len(receipt.get("repaired", [])),
                "exit_code": code,
            }
            if files := receipt.get("file_dispatch_reuse"):
                usage.update(
                    files_collected=files["collected"],
                    files_reused_initial_lookup=files["initial_lookup"],
                    files_reused_after_lookup=files["after_lookup"],
                )
            print(
                "ci_testmon_proof_usage", json.dumps(usage, sort_keys=True), flush=True
            )
        return code


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("args", nargs=argparse.REMAINDER)
    options = parser.parse_args()
    return run(
        options.args[1:] if options.args[:1] == ["--"] else options.args, options.junit
    )


if __name__ == "__main__":
    sys.exit(main())
