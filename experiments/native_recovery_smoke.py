"""Check a lost worker against a disposable API 1.2 service."""

import argparse
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest


def setup(root: Path, base_url: str, marker: Path, cases: str) -> None:
    root.mkdir()
    (root / "pytest.ini").write_text(f"[pytest]\ntmnet_url={base_url}\n")
    (root / ".gitignore").write_text(".pytest_cache/\n__pycache__/\n")
    (root / "test_cases.py").write_text(
        "import os\n"
        f"def record(value):\n    with open({str(marker)!r}, 'a', encoding='utf-8') as output:\n"
        "        output.write(value + '\\n')\n" + cases
    )
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "."], cwd=root, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", type=Path, required=True)
    options = parser.parse_args()
    os.environ["TMNET_API_KEY"] = options.api_key_file.read_text().strip()
    checkout = str(Path(__file__).resolve().parents[1])
    os.environ["PYTHONPATH"] = checkout
    common = [
        "-q",
        "--tmnet",
        "--tmnet-transport=v2",
        "--log-cli-level=INFO",
        "test_cases.py",
    ]

    with TemporaryDirectory(prefix="testmon-native-worker-loss-") as scratch:
        directory = Path(scratch)
        root = directory / "worker-loss"
        trace = directory / "worker-loss.log"
        setup(
            root,
            options.url,
            trace,
            """
def test_crashed():
    record("crash")
    os._exit(23)


def test_survivor():
    record("survivor")
""",
        )
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                *common,
                "-n1",
                "--dist=loadfile",
                "--max-worker-restart=1",
            ],
            cwd=root,
            text=True,
            capture_output=True,
        )
        print(result.stdout)
        assert result.returncode == pytest.ExitCode.TESTS_FAILED, result.stderr
        assert trace.read_text().splitlines() == ["crash", "survivor"]
        print(
            "The original crash remained failed and the replacement ran the surviving case."
        )


if __name__ == "__main__":
    main()
