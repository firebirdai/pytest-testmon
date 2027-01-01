import pytest

pytest_plugins = ("pytester",)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_exact_file_and_missing_input_selection(pytester, workers):
    if workers:
        pytest.importorskip("xdist")
    values = pytester.path / "values.yaml"
    values.write_text("registry: ghcr.io\n")
    pytester.makepyfile(
        test_values="""
            from testmon.consumption.files import read_text

            def test_registry():
                assert read_text("values.yaml") == "registry: ghcr.io\\n"
        """,
        test_optional="""
            from testmon.consumption.files import read_text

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


@pytest.mark.parametrize("workers", [(), ("-n", "16", "--dist", "loadfile")])
@pytest.mark.parametrize("dynamic", [False, True])
def test_cached_module_fixture_inputs_select_all_consumers(pytester, workers, dynamic):
    if workers:
        pytest.importorskip("xdist")
    values = pytester.path / "shared.yaml"
    values.write_text("runner: enigma\n")
    fixture = """
        import pytest
        from testmon.consumption.files import read_text

        @pytest.fixture(scope="module")
        def loaded_runner():
            return read_text("shared.yaml").strip()

        @pytest.fixture(scope="module")
        def runner_name(loaded_runner):
            return loaded_runner.split(": ", 1)[1]
    """
    if dynamic:
        fixture = fixture.replace(
            "def runner_name(loaded_runner):",
            'def runner_name(request):\n            loaded_runner = request.getfixturevalue("loaded_runner")',
        )
    pytester.makeconftest(fixture)
    pytester.makepyfile(
        test_runners="""
            def test_first(runner_name):
                assert runner_name == "enigma"

            def test_second(runner_name):
                assert runner_name.startswith("enig")
        """,
        test_independent="def test_independent(): pass",
    )
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=3)
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    values.write_text("runner: wrong\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=2)
