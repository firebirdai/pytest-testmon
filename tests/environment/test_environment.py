import sys

from testtorrent.environment import environment


def install(site, version):
    info = site / f"demo-{version}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: demo\nVersion: {version}\n")


def test_the_same_installation_and_files_give_the_same_string(tmp_path, monkeypatch):
    (tmp_path / "conftest.py").write_text("x = 1\n")
    first = environment(str(tmp_path))
    monkeypatch.setattr(sys, "path", list(reversed(sys.path)))
    assert environment(str(tmp_path)) == first


def test_a_changed_patch_version_of_any_installed_distribution_changes_it(tmp_path, monkeypatch):
    install(tmp_path / "one", "1.0.0")
    install(tmp_path / "two", "1.0.1")
    base = list(sys.path)
    results = []
    for site in ("one", "two"):
        monkeypatch.setattr(sys, "path", [str(tmp_path / site), *base])
        results.append(environment(str(tmp_path / "project")))
    assert results[0] != results[1]


def test_a_changed_byte_in_a_pytest_configuration_file_or_a_conftest_changes_it(tmp_path):
    names = [
        "pytest.ini", ".pytest.ini", "pytest.toml", "pyproject.toml",
        "tox.ini", "setup.cfg", "conftest.py", "a/b/conftest.py",
    ]
    (tmp_path / "a" / "b").mkdir(parents=True)
    states = [environment(str(tmp_path))]
    for name in names:
        for body in ("1", "2"):
            (tmp_path / name).write_text(body)
            states.append(environment(str(tmp_path)))
    assert len(set(states)) == len(states)
    # the same bytes in another directory are a different state
    (tmp_path / "a" / "b" / "conftest.py").rename(tmp_path / "a" / "conftest.py")
    moved = environment(str(tmp_path))
    assert moved != states[-1]
    # hidden directories, virtualenvs and node_modules are not walked
    for skipped in (".hidden", "node_modules", "venv"):
        (tmp_path / skipped).mkdir()
        (tmp_path / skipped / "conftest.py").write_text("1")
    (tmp_path / "venv" / "pyvenv.cfg").write_text("home = x")
    assert environment(str(tmp_path)) == moved


def test_a_different_interpreter_version_changes_it(tmp_path, monkeypatch):
    before = environment(str(tmp_path))
    monkeypatch.setattr(sys, "version", "3.99.0")
    assert environment(str(tmp_path)) != before
