import pytest

pytest_plugins = ("pytester",)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_exact_file_and_missing_input_selection(pytester, workers):
    values = pytester.path / "values.yaml"
    values.write_text("registry: ghcr.io\n")
    pytester.makepyfile(
        test_values="""
            from testmon.file_inputs import read_text

            def test_registry():
                assert read_text("values.yaml") == "registry: ghcr.io\\n"
        """,
        test_optional="""
            from testmon.file_inputs import read_text

            def test_local_override():
                try:
                    contents = read_text("override.yaml")
                except FileNotFoundError:
                    return
                assert contents == "enabled: false\\n"
        """,
        test_unrelated="def test_unrelated():\n    assert True\n",
    )

    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=3)
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)

    values.write_text(" registry: ghcr.io\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=1)
    values.write_text("registry: ghcr.io\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)

    (pytester.path / "override.yaml").write_text("enabled: true\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=1)
    (pytester.path / "override.yaml").unlink()
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)
