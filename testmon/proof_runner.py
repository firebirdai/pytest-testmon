"""Run pytest with one targeted repair when previously reused proofs are withdrawn."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree


def case_identity(case: ElementTree.Element) -> tuple[str | None, str | None]:
    return case.get("classname"), case.get("name")


def combine_reports(first: Path, repair: Path, targets: set[tuple[str, str]]) -> bool:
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
    return (
        len(cases) == len(targets)
        and {case_identity(case) for case in cases} == targets
        and not any(
            case.find(outcome) is not None
            for case in cases
            for outcome in ("failure", "error", "skipped")
        )
    )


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
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            targets = {
                (manifest[node]["classname"], manifest[node]["name"])
                for node in invalidated
            }
            env.pop("TESTMON_V2_PROOF_MANIFEST")
            env.pop("TESTMON_V2_PROOF_RECEIPT")
            env["TESTMON_V2_PROOF_REPAIR"] = json.dumps(invalidated)
            repaired_junit = Path(scratch) / "repair.xml"
            result = subprocess.run(
                [
                    *command,
                    "--testmon-noselect",
                    "--testmon-nocollect",
                    f"--junitxml={repaired_junit}",
                ],
                env=env,
                check=False,
            )
            complete = repaired_junit.is_file() and combine_reports(
                junit, repaired_junit, targets
            )
            code = result.returncode or int(not complete)
            receipt["repaired"] = invalidated if code == 0 else []
        if destination:
            Path(destination).write_text(
                json.dumps(receipt, sort_keys=True), encoding="utf-8"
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
