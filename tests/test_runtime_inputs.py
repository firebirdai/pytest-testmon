import os
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest
from _pytest.pathlib import scandir

from testmon.consumption import (
    FILE_INPUT_PREFIX,
    active_files,
    collect_import_inputs,
    input_identity,
)
from testmon.consumption import OPAQUE, enable_runtime_audit

pytest_plugins = ("pytester",)


@pytest.fixture(autouse=True)
def runtime_audit(request: pytest.FixtureRequest) -> None:
    request.addfinalizer(enable_runtime_audit())


def test_worker_thread_read_records_the_file_input(tmp_path: Path) -> None:
    path = tmp_path / "data.json"
    _ = path.write_text("{}")
    name = FILE_INPUT_PREFIX + path.name
    observed: dict[str, str | None] = {}
    with ThreadPoolExecutor(max_workers=1) as pool:
        token = active_files.set((tmp_path.resolve(), observed))
        try:
            assert pool.submit(path.read_text).result() == "{}"
        finally:
            active_files.reset(token)

    assert observed[name] == input_identity(tmp_path, name)


@pytest.mark.parametrize("event", ["os.fork", "os.forkpty", "sqlite3.connect"])
def test_native_or_child_io_prevents_reuse(tmp_path: Path, event: str) -> None:
    observed: dict[str, str | None] = {}
    token = active_files.set((tmp_path.resolve(), observed))
    try:
        if event == "sqlite3.connect":
            with closing(sqlite3.connect(":memory:")):
                pass
        else:
            sys.audit(event)
    finally:
        active_files.reset(token)

    assert observed == {OPAQUE: None}


def test_only_application_directory_scans_record_listing_inputs(tmp_path: Path) -> None:
    path = tmp_path / "unit"
    path.mkdir()
    (path / "test_config.py").touch()
    observed: dict[str, str | None] = {}
    token = active_files.set((tmp_path.resolve(), observed))
    try:
        assert len(scandir(path)) == 1
        assert observed == {}
        with os.scandir(path) as entries:
            assert [entry.name for entry in entries] == ["test_config.py"]
    finally:
        active_files.reset(token)

    ((name, identity),) = observed.items()
    assert identity == input_identity(tmp_path, name)
    (path / "__pycache__").mkdir()
    assert identity != input_identity(tmp_path, name)


def test_pytest_folder_without_conftest_reuses_results_after_bytecode_write(
    pytester: pytest.Pytester,
) -> None:
    _ = pytester.makeconftest(
        """
        from testmon.consumption.runtime import enable_runtime_audit

        def pytest_configure(config):
            config.add_cleanup(enable_runtime_audit())
        """
    )
    unit = pytester.path / "tests" / "unit"
    unit.mkdir(parents=True)
    for name in ("alpha", "beta"):
        _ = (unit / f"test_{name}.py").write_text(f"def test_{name}():\n    pass\n")

    pytester.runpytest_subprocess("--testmon", "tests/unit").assert_outcomes(passed=2)
    (unit / "__pycache__").mkdir(exist_ok=True)
    pytester.runpytest_subprocess("--testmon", "tests/unit").assert_outcomes(passed=0)


@pytest.mark.parametrize("collecting", [False, True])
def test_collection_uses_block_tracking_but_runtime_source_reads_record_the_file(
    tmp_path: Path, collecting: bool
) -> None:
    source = tmp_path / "testmon_audited_module.py"
    content = "VALUE = 1\n"
    _ = source.write_text(content)
    name = FILE_INPUT_PREFIX + source.name
    expected = input_identity(tmp_path, name)
    spec = spec_from_file_location(source.stem, source)
    assert spec is not None and spec.loader is not None
    module = module_from_spec(spec)
    observed: dict[str, str | None] = {}
    token = active_files.set((tmp_path.resolve(), observed))
    import_token = collect_import_inputs.set({} if collecting else None)
    try:
        spec.loader.exec_module(module)
        assert observed == ({} if collecting else {name: expected})
        assert source.read_text() == content
    finally:
        collect_import_inputs.reset(import_token)
        active_files.reset(token)

    assert observed[name] == expected
