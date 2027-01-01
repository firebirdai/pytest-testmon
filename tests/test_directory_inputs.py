import pytest

pytest_plugins = ("pytester",)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_content_fingerprint_selects_fixture_dependents(pytester, workers):
    if workers:
        pytest.importorskip("xdist")
    migrations = pytester.path / "migrations"
    migrations.mkdir()
    original = migrations / "first.sql"
    original.write_text("valid\n")
    pytester.makeconftest(
        """
        from pathlib import Path

        import pytest
        from testmon.consumption.files import record_file_glob

        @pytest.fixture(scope="session")
        def schema():
            folder = Path("migrations")
            record_file_glob(folder, "*.sql")
            return {p.name: p.read_text() for p in folder.glob("*.sql")}
        """
    )
    pytester.makepyfile(
        test_schema="""
            def test_schema(schema):
                assert schema == {"first.sql": "valid\\n"}
        """,
        test_unrelated="def test_unrelated():\n    assert True\n",
    )
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=2)
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    (migrations / "notes.txt").write_text("outside the graph\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    original.write_text("broken\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=1)
    original.write_text("valid\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)
    new = migrations / "new.sql"
    new.write_text("valid\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=1)
    new.unlink()
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_directory_membership_selects_only_tests_that_read_it(pytester, workers):
    if workers:
        pytest.importorskip("xdist")
    entries = pytester.path / "workflows"
    entries.mkdir()
    (entries / "first.yml").write_text("checks: true\n")
    pytester.makepyfile(
        test_workflows="""
            from testmon.consumption.files import glob_paths
            from testmon.consumption.files import read_text

            def test_workflows_declare_the_checks():
                for candidate in glob_paths("workflows", "*.yml"):
                    assert read_text(candidate) == "checks: true\\n"
        """,
        test_unrelated="def test_unrelated():\n    assert True\n",
    )
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=2)
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    (entries / "notes.md").write_text("nonmatching entry\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    invalid = entries / "second.yml"
    invalid.write_text("checks: false\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(failed=1)
    invalid.unlink()
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)
    (entries / "first.yml").unlink()
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=1)


@pytest.mark.parametrize("workers", [(), ("-n", "2", "--dist", "loadfile")])
def test_collection_membership_cannot_hide_new_parameter_ids(pytester, workers):
    if workers:
        pytest.importorskip("xdist")
    entries = pytester.path / "workflows"
    entries.mkdir()
    (entries / "first.yml").write_text("checks: true\n")
    pytester.makepyfile(
        test_discovery="""
            import pytest
            from testmon.consumption.files import glob_paths
            from testmon.consumption.files import read_text

            @pytest.mark.parametrize("workflow", glob_paths("workflows", "*.yml"), ids=lambda path: path.name)
            def test_workflow(workflow):
                assert read_text(workflow) == "checks: true\\n"
        """,
        test_unrelated="def test_unrelated():\n    assert True\n",
    )

    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=2)
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(passed=0)
    (entries / "new.yml").write_text("checks: false\n")
    pytester.runpytest_subprocess("--testmon", *workers).assert_outcomes(
        passed=1, failed=1
    )
