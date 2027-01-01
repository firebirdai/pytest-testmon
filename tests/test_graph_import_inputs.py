"""What the capture plugin records about imports, at collection and while running."""

import json
import subprocess

from testmon.consumption import FILE_INPUT_PREFIX
from testmon.import_graph import IMPORT_INPUT_PREFIX, parse_import_slot
from testmon.evidence import OBSERVED

pytest_plugins = ("pytester",)

CONFTEST = f"""
    import json
    from pathlib import Path

    import pytest

    from testmon.import_graph.core import ImportRecorder
    from testmon.app.capture import PhaseCapture

    captured = {{}}


    @pytest.hookimpl(tryfirst=True)
    def pytest_configure(config):
        config.testmon_imports = ImportRecorder(config.rootpath)
        config.testmon_imports.install()
        config.add_cleanup(config.testmon_imports.restore)
        config.pluginmanager.register(PhaseCapture(config), "testmon-capture-observer")


    def pytest_runtest_logreport(report):
        if report.when == "call":
            captured[report.nodeid] = getattr(report, {OBSERVED!r}, {{}})


    def pytest_sessionfinish(session):
        capture = session.config.pluginmanager.get_plugin("testmon-capture-observer")
        Path("observed.json").write_text(
            json.dumps({{"collection": capture.collection, "call": captured}})
        )
"""


def observe(pytester, **modules):
    pytester.makeconftest(CONFTEST)
    pytester.makepyfile(**modules)
    subprocess.run(["git", "init", "-q"], cwd=pytester.path, check=True)
    pytester.runpytest_subprocess("-p", "no:testmon").assert_outcomes(passed=1)
    return json.loads((pytester.path / "observed.json").read_text())


def closure(observed):
    """Each recorded member of the test module's own import closure and its kind."""
    result = {}
    for slot in observed["collection"]["test_a.py"]:
        if slot.startswith(IMPORT_INPUT_PREFIX):
            scope, kind, member = parse_import_slot(slot)
            if scope == "module":
                result[member] = kind
    return result


def test_collection_records_the_transitive_closure_of_a_test_module(pytester):
    observed = observe(
        pytester,
        base="LIMIT = 1\n",
        plain="import base\n\ndef limit():\n    return base.LIMIT\n",
        other="VALUE = 1\n",
        test_a="import plain\n\ndef test_a():\n    assert plain.limit() == 1\n",
    )

    # Only the function bodies of inert modules may be left to call observation.
    assert closure(observed) == {
        "base.py": "inert",
        "plain.py": "inert",
        "test_a.py": "inert",
    }


def test_a_module_that_calls_at_import_keeps_its_imports_whole(pytester):
    observed = observe(
        pytester,
        plain="def limit():\n    return 1\n",
        eager="import plain\n\nVALUE = plain.limit()\n",
        test_a="import eager\n\ndef test_a():\n    assert eager.VALUE == 1\n",
    )

    assert closure(observed) == {
        "eager.py": "file",
        "plain.py": "file",
        "test_a.py": "inert",
    }


def test_an_import_made_while_the_test_runs_is_read_as_a_whole_file(pytester):
    observed = observe(
        pytester,
        lazy="from deeper import VALUE\n",
        deeper="VALUE = 1\n",
        test_a="def test_a():\n    import lazy\n    assert lazy.VALUE == 1\n",
    )

    reads = observed["call"]["test_a.py::test_a"]
    assert {FILE_INPUT_PREFIX + "lazy.py", FILE_INPUT_PREFIX + "deeper.py"} <= set(
        reads
    )
    assert "lazy.py" not in closure(observed)
