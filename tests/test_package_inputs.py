import os
from pathlib import Path

import pytest

from testmon.live_results import matching_results
from testmon.package_inputs import PACKAGE_PREFIX, package_identity
from testmon.process_code import read_source_sha
from tests.test_v2_dependencies import v2_run as v2_run

pytest.importorskip("xdist")
pytest_plugins = ("pytester",)


def install(site: Path, package: str, version: str, value: int) -> Path:
    module = site / f"{package}.py"
    module.write_text(f"VALUE = {value}\n")
    info = site / f"{package}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Name: {package}\nVersion: {version}\n")
    (info / "top_level.txt").write_text(f"{package}\n")
    (info / "RECORD").write_text(f"{module.name},,\n")
    return module


def test_only_installed_package_consumers_run_after_replacement(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, v2_run
) -> None:
    site = pytester.path.parent / "site-packages"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    library = install(site, "example_library", "1.0", 1)
    pytester.makepyfile(
        test_constant="from example_library import VALUE\ndef test_value(): assert VALUE == 1",
        test_runtime="""
        import pytest

        @pytest.fixture(scope="module")
        def current():
            import example_library
            return example_library.VALUE

        def test_fixture(current): assert current == 1
        def test_independent(): pass
        """,
        test_optional="""
        def test_optional():
            try:
                import example_library
            except ImportError:
                return
            assert example_library.VALUE == 1
        """,
    )
    run, calls = v2_run
    run().assert_outcomes(passed=4)
    run().assert_outcomes()

    install(site, "other_library", "2.0", 100)
    run().assert_outcomes()
    (site / "example_library-1.0.dist-info" / "METADATA").write_text(
        "Name: example_library\nVersion: 1.0.1\n"
    )
    run().assert_outcomes(passed=3)
    library.write_text("VALUE = 22\n")
    run().assert_outcomes(failed=3)
    scopes = {
        call["params"][1] for call in calls if call["method"] == "initiate_execution"
    }
    assert len(scopes) == 1


def test_missing_optional_package_becoming_available_reruns_its_consumer(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, v2_run
) -> None:
    site = pytester.path.parent / "optional-site"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    pytester.makepyfile(
        test_optional="""
        def test_optional():
            try:
                import optional_library
            except ImportError:
                return
            assert optional_library.VALUE == 1

        def test_control(): pass
        """
    )
    run, _ = v2_run
    run().assert_outcomes(passed=2)
    install(site, "optional_library", "1.0", 1)
    run().assert_outcomes(passed=1)
    (site / "optional_library.py").unlink()
    run().assert_outcomes(passed=1)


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


def test_reporting_io_is_not_an_input_to_a_buffered_test(
    pytester: pytest.Pytester, v2_run
) -> None:
    pytester.makeconftest(
        """
        import sys
        import pytest

        @pytest.hookimpl(wrapper=True, tryfirst=True)
        def pytest_runtest_makereport(item, call):
            report = yield
            if report.when == "teardown":
                sys.audit("os.fork")
            return report
        """
    )
    pytester.makepyfile(test_pair="def test_a(): pass\ndef test_b(): pass")
    run, _ = v2_run
    run().assert_outcomes(passed=2)
    run().assert_outcomes()


def test_shared_module_import_only_invalidates_tests_reading_the_package(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, v2_run
) -> None:
    site = pytester.path.parent / "module-site"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    library = install(site, "sample_settings_lib", "1.0", 1)
    pytester.makepyfile(
        settings="""
        import sample_settings_lib
        def current(): return sample_settings_lib.VALUE
        def other(): return 1
        """,
        test_app="""
        import settings
        def test_current(): assert settings.current() == 1
        def test_other(): assert settings.other() == 1
        """,
    )
    run, _ = v2_run
    run().assert_outcomes(passed=2)
    library.write_text("VALUE = 22\n")
    run().assert_outcomes(failed=1)


def test_shared_fixture_finalization_depends_on_teardown_but_not_closing_test_body(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, v2_run
) -> None:
    site = pytester.path.parent / "teardown-site"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    library = install(site, "case_library", "1.0", 1)
    finalizer = install(site, "teardown_library", "1.0", 1)
    pytester.makepyfile(
        test_pair="""
        import pytest
        @pytest.fixture(scope="module", autouse=True)
        def shared():
            yield
            import teardown_library
            assert teardown_library.VALUE > 0

        def test_first(): pass
        def test_last():
            import case_library
            assert case_library.VALUE > 0
        """
    )
    run, _ = v2_run
    run().assert_outcomes(passed=2)
    library.write_text("VALUE = 22\n")
    run().assert_outcomes(passed=1)
    finalizer.write_text("VALUE = 33\n")
    run().assert_outcomes(passed=2)


def test_declared_transitive_version_and_cached_dynamic_imports_invalidate_users(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch, v2_run
) -> None:
    site = pytester.path.parent / "transitive-site"
    site.mkdir()
    monkeypatch.setenv("PYTHONPATH", str(site), prepend=os.pathsep)
    install(site, "inner_library", "1.0", 1)
    install(site, "outer_library", "1.0", 1)
    (site / "outer_library-1.0.dist-info" / "METADATA").write_text(
        "Name: outer_library\nVersion: 1.0\nRequires-Dist: inner-library>=1\n"
    )
    pytester.makepyfile(
        test_app="""
        import importlib
        import inner_library
        import outer_library

        def test_static(): assert outer_library.VALUE == 1
        def test_dynamic(): assert importlib.import_module("inner_library").VALUE == 1
        def test_control(): pass
        """,
    )
    run, _ = v2_run
    run().assert_outcomes(passed=3)
    (site / "inner_library-1.0.dist-info" / "METADATA").write_text(
        "Name: inner_library\nVersion: 2.0\n"
    )
    run().assert_outcomes(passed=2)
