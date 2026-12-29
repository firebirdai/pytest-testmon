import pytest

pytest_plugins = ("pytester",)


@pytest.mark.parametrize(
    "option", ["--ignore=slow", "--ignore-glob=slow*", "--deselect=slow"]
)
def test_filters_in_addopts_still_skip_unchanged_files(
    pytester: pytest.Pytester, option: str
) -> None:
    pytester.makeini(f"[pytest]\naddopts = {option}")
    pytester.makepyfile(
        test_fast="""
        from pathlib import Path
        Path("imported").touch()
        def test_fast(): pass
        """
    )
    pytester.runpytest_inprocess("--testmon").assert_outcomes(passed=1)
    marker = pytester.path / "imported"
    marker.unlink()
    pytester.runpytest_inprocess("--testmon").assert_outcomes()
    assert not marker.exists()
