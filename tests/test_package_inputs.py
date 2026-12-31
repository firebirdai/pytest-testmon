from importlib import metadata
from pathlib import Path

import pytest

from testmon.revision.packages import distribution_record
from testmon.live_results import matching_results
from testmon.package_inputs import (
    PACKAGE_PREFIX,
    package_identity,
    package_owners,
    requirements,
)
from testmon.process_code import read_source_sha


def install(site: Path, package: str, version: str, value: int) -> Path:
    module = site / f"{package}.py"
    module.write_text(f"VALUE = {value}\n")
    info = site / f"{package}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Name: {package}\nVersion: {version}\n")
    (info / "top_level.txt").write_text(f"{package}\n")
    (info / "RECORD").write_text(f"{module.name},,\n")
    package_owners.cache_clear()
    requirements.cache_clear()
    return module


def test_package_record_does_not_change_on_an_unrelated_install(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(tmp_path)
    install(tmp_path, "example_library", "1.0", 1)
    before = distribution_record(metadata.distribution("example_library"))
    assert len(before) == 64
    install(tmp_path, "other_library", "2.0", 7)
    assert before == distribution_record(metadata.distribution("example_library"))
    (tmp_path / "example_library-1.0.dist-info" / "METADATA").write_text(
        "Name: example_library\nVersion: 1.0.1\n"
    )
    assert before != distribution_record(metadata.distribution("example_library"))


def test_absent_optional_package_identity_changes_when_it_appears(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(tmp_path)
    missing = package_identity("optional_library")
    installed = install(tmp_path, "optional_library", "1.0", 1)
    assert package_identity("optional_library") != missing
    installed.unlink()
    assert package_identity("optional_library") == missing


def test_transitive_installed_package_dependency_changes_identity(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(tmp_path)
    install(tmp_path, "inner_library", "1.0", 1)
    install(tmp_path, "outer_library", "1.0", 1)
    (tmp_path / "outer_library-1.0.dist-info" / "METADATA").write_text(
        "Name: outer_library\nVersion: 1.0\nRequires-Dist: inner-library>=1\n"
    )
    before = package_identity("outer_library")
    (tmp_path / "inner_library-1.0.dist-info" / "METADATA").write_text(
        "Name: inner_library\nVersion: 2.0\n"
    )
    requirements.cache_clear()
    assert package_identity("outer_library") != before


def test_live_confirmation_rechecks_native_package_contents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "site"
    package = site / "artifact_sample"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    binary = package / "native.so"
    binary.write_bytes(b"first")
    monkeypatch.syspath_prepend(site)
    source = tmp_path / "test_source.py"
    source.write_text("def test_sample(): pass\n")
    name = source.name + "::test_sample"
    base = dict(test_name=name, fingerprint="one", verdict="passed")
    rows = [
        dict(base, path=source.name, contents=read_source_sha(str(source))[1]),
        dict(
            base,
            path=PACKAGE_PREFIX + package.name,
            contents=package_identity(package.name),
        ),
    ]
    assert matching_results(rows, [name], tmp_path, {}) == {name}
    binary.write_bytes(b"replacement")
    assert not matching_results(rows, [name], tmp_path, {})
