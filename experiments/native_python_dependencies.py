"""Grade function dependencies through ordinary pytest and the native service."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from testmon.run_api import RunAPI
from testmon.http import ApiSession

SOURCE = """from pathlib import Path

RUN_MARKER = {marker!r}
FIXTURE_ID = {identity!r}


def from_a():
    return 11


def from_b():
    return 22


def test_answer():
    Path(RUN_MARKER).write_text("body")
    branch = Path("branch.txt").read_text()
    value = from_b() if branch == "B" else from_a()
    assert value > 0
"""

IMPORT_PROBE = """import os
import sys


def observe(event, arguments):
    if event == "exec" and arguments:
        code = arguments[0]
        if code.co_name == "<module>" and os.path.realpath(code.co_filename) == os.environ["PROBE_SOURCE"]:
            with open(os.environ["PROBE_IMPORT"], "a", encoding="utf8") as marker:
                marker.write("import\\n")


def pytest_configure(config):
    sys.addaudithook(observe)
"""


def consumed_roles(api, edges):
    """The roles of a bound question, with the shared groups opened up."""
    for role, target in edges:
        if role in {"inputs", "reads", "code"} or role.startswith("page:"):
            group = api.exchange((), {}, want=(target,))[target]
            yield from consumed_roles(api, group.edges)
        else:
            yield role


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--api-key-file", required=True, type=Path)
    parser.add_argument("--logs", type=Path)
    args = parser.parse_args()
    if args.logs:
        args.logs.mkdir(parents=True, exist_ok=True)
    key = args.api_key_file.read_text().strip()
    session = ApiSession(args.url, key, 5)
    repo = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="testmon-code-probe-") as temp:
        fixture = Path(temp)
        checkout = fixture / "checkout"
        checkout.mkdir()
        module = checkout / "test_answer.py"
        body = fixture / "body"
        imports = fixture / "imports"
        (fixture / "import_probe.py").write_text(IMPORT_PROBE)
        (checkout / "pytest.ini").write_text(f"[pytest]\ntmnet_url = {args.url}\n")
        (checkout / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n")
        source = SOURCE.format(marker=str(body), identity=uuid4().hex)
        module.write_text(source)
        branch = checkout / "branch.txt"
        branch.write_text("A")
        subprocess.run(["git", "init", "-q"], cwd=checkout, check=True)
        subprocess.run(["git", "add", "."], cwd=checkout, check=True)
        receipts = {}

        def run(label, *, executes, imports_module, exitcode=0, plugins=()):
            imports.unlink(missing_ok=True)
            body.unlink(missing_ok=True)
            for cache in (".pytest_cache", "__pycache__"):
                shutil.rmtree(checkout / cache, ignore_errors=True)
            subprocess.run(["git", "add", "."], cwd=checkout, check=True)
            child = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pytest",
                    "--tmnet",
                    "--tmnet-transport=v2",
                    "-p",
                    "import_probe",
                    *plugins,
                    "--log-cli-level=DEBUG",
                    "-q",
                    "test_answer.py",
                ],
                cwd=checkout,
                env={
                    **os.environ,
                    "PYTHONPATH": os.pathsep.join(map(str, (repo, fixture))),
                    "TMNET_API_KEY": key,
                    "PROBE_SOURCE": str(module.resolve()),
                    "PROBE_IMPORT": str(imports),
                },
                text=True,
                capture_output=True,
            )
            output = child.stdout + child.stderr
            if args.logs:
                (args.logs / f"{label}.log").write_text(output)
            assert child.returncode == exitcode, output
            entered = imports.read_text().splitlines() if imports.exists() else []
            assert entered == (["import"] if imports_module else []), output
            assert body.exists() == executes, output
            run_id = re.search(r"Testmon run ([a-f0-9-]{36})", output)
            assert run_id, output
            phases = [
                json.loads(line.partition("Testmon observation receipt ")[2])
                for line in output.splitlines()
                if "Testmon observation receipt " in line
            ]
            bodies = [phase for phase in phases if phase["phase"] == "body"]
            assert len(bodies) == int(executes), output
            edges = []
            if bodies:
                question = bodies[0]["question"]
                api = RunAPI(session, run_id[1])
                bound = api.exchange((), {}, want=(question,))[question]
                edges = sorted(consumed_roles(api, bound.edges))
            receipts[label] = {
                "run": run_id[1],
                "imports": len(entered),
                "bodies": bodies,
                "edges": edges,
                "exit": child.returncode,
            }
            return bodies[0]["question"] if bodies else None

        a_question = run("first_a", executes=True, imports_module=True)
        assert (
            "code:python-function:test_answer.py:from_a" in receipts["first_a"]["edges"]
        )
        assert (
            "code:python-function:test_answer.py:from_b"
            not in receipts["first_a"]["edges"]
        )
        source = source.replace("return 22", "return 23")
        module.write_text(source)
        run("unchanged_a_after_uncalled_b_edit", executes=False, imports_module=False)
        branch.write_text("B")
        b_question = run("take_unseen_b", executes=True, imports_module=True)
        assert b_question != a_question
        assert (
            "code:python-function:test_answer.py:from_b"
            in receipts["take_unseen_b"]["edges"]
        )
        assert (
            "code:python-function:test_answer.py:from_a"
            not in receipts["take_unseen_b"]["edges"]
        )
        source = source.replace("return 11", "return 12")
        module.write_text(source)
        run("unchanged_b_after_uncalled_a_edit", executes=False, imports_module=False)
        source = source.replace("return 23", "return -1")
        module.write_text(source)
        failed_b = run("taken_b_fails", executes=True, imports_module=True, exitcode=1)
        assert b_question != failed_b

        branch.write_text("A")
        raw = source.replace(
            '    branch = Path("branch.txt").read_text()',
            '    assert Path(__file__).read_text()\n    branch = Path("branch.txt").read_text()',
        )
        module.write_text(raw)
        reader_question = run("source_read", executes=True, imports_module=True)
        assert (
            "read:@testmon-file-v2:test_answer.py" in receipts["source_read"]["edges"]
        )
        module.write_text(raw.replace("return -1", "return -2"))
        assert (
            run("source_read_after_uncalled_edit", executes=True, imports_module=True)
            != reader_question
        )

        decorated = source.replace(
            "def from_a():",
            "def passthrough(fn):\n    return fn\n\n\n@passthrough\ndef from_a():",
        )
        module.write_text(decorated)
        opaque = run("dynamic_definition", executes=True, imports_module=True)
        module.write_text(decorated.replace("return -1", "return -2"))
        assert (
            run(
                "dynamic_definition_after_uncalled_edit",
                executes=True,
                imports_module=True,
            )
            != opaque
        )
        assert (
            "read:@testmon-file-v2:test_answer.py"
            in receipts["dynamic_definition"]["edges"]
        )

        (fixture / "custom_collection.py").write_text(
            "def pytest_collection_modifyitems(config, items):\n    return None\n"
        )
        custom = ("-p", "custom_collection")
        product = checkout / "calculations.py"
        product_source = (
            "def called():\n    return 11\n\ndef unused():\n    return 22\n"
        )
        product.write_text(product_source)
        module.write_text(
            "from pathlib import Path\n"
            "from calculations import called\n\n"
            "def test_product():\n"
            f"    Path({str(body)!r}).write_text('body')\n"
            "    assert called() == 11\n"
        )
        run("product_body", executes=True, imports_module=True, plugins=custom)
        product_edges = receipts["product_body"]["edges"]
        assert "test-source" in product_edges
        assert "code:python-function:calculations.py:called" in product_edges
        assert "read:@testmon-file-v2:calculations.py" not in product_edges
        product.write_text(product_source.replace("return 22", "return 23"))
        run(
            "product_unused_sibling",
            executes=False,
            imports_module=True,
            plugins=custom,
        )
        product.write_text(product_source.replace("return 11", "return -1"))
        run(
            "product_changed_function",
            executes=True,
            imports_module=True,
            exitcode=1,
            plugins=custom,
        )
        print(json.dumps(receipts, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
