"""The behaviours of ``features/peers``, each test named by its sentence in docs/client.md."""

import subprocess
import sys
import time

pytest_plugins = ("pytester", "tests.graph_project")


def suite(project, count=4):
    for number in range(count):
        project.write(
            f"test_{number}.py",
            f"""
            import os
            from pathlib import Path

            with Path(os.environ["IMPORTED"]).open("a") as log:
                log.write(f"test_{number} {{os.getpid()}}\\n")


            def test_a():
                record()
            """,
        )


def imported(path):
    lines = path.read_text().splitlines() if path.exists() else []
    path.write_text("")
    return [line.split() for line in lines]


def peers(project):
    return project.run("--testtorrent-peers", "2", "--testtorrent-batch", "1")


def test_a_peer_imports_only_the_files_it_runs(project, monkeypatch, tmp_path):
    """A peer imports only the files it runs."""
    log = tmp_path / "imported"
    monkeypatch.setenv("IMPORTED", str(log))
    suite(project)

    assert peers(project) == (0, 4)

    files = [name for name, _ in imported(log)]
    assert sorted(files) == ["test_0", "test_1", "test_2", "test_3"]


def test_a_file_already_answered_is_imported_by_nobody(project, monkeypatch, tmp_path):
    """A file already answered is imported by nobody."""
    log = tmp_path / "imported"
    monkeypatch.setenv("IMPORTED", str(log))
    suite(project)
    assert peers(project) == (0, 4)
    imported(log)

    assert peers(project) == (0, 0)

    assert imported(log) == []


def test_a_peer_process_ends_after_its_batch_so_memory_never_carries_over(
    project, monkeypatch, tmp_path
):
    """A peer process ends after its batch, so memory never carries from one batch to the next."""
    log = tmp_path / "imported"
    monkeypatch.setenv("IMPORTED", str(log))
    suite(project)

    assert peers(project) == (0, 4)

    processes = [pid for _, pid in imported(log)]
    assert len(set(processes)) == 4


def launcher(project, *arguments):
    """One job's launcher, as a command of its own."""
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tmnet",
            "--tmnet-transport=v2",
            "-o",
            f"tmnet_url={project.service.url}",
            "--testtorrent-peers",
            "1",
            "--testtorrent-batch",
            "1",
            *arguments,
        ],
        cwd=project.root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def test_two_peers_never_both_start_a_file_while_another_file_is_unstarted(
    project, monkeypatch, tmp_path
):
    """Two peers never both start a file while another file is unstarted."""
    log = tmp_path / "imported"
    monkeypatch.setenv("IMPORTED", str(log))
    monkeypatch.setenv("TMNET_API_KEY", "key")
    for number in range(8):
        project.write(
            f"test_{number}.py",
            f"""
            import os
            import time
            from pathlib import Path

            with Path(os.environ["IMPORTED"]).open("a") as log:
                log.write(f"test_{number} {{os.getpid()}}\\n")


            def test_a():
                time.sleep(2)
            """,
        )

    subprocess.run(["git", "init", "-q"], cwd=project.root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=project.root, check=True)
    first = launcher(project)
    # The second job starts while the first is inside its first file.
    deadline = time.monotonic() + 30
    while not (log.exists() and log.read_text()):
        assert time.monotonic() < deadline and first.poll() is None
        time.sleep(0.05)
    second = launcher(project)
    outputs = [process.communicate(timeout=60)[0] for process in (first, second)]

    assert [first.returncode, second.returncode] == [0, 0], outputs
    started = [name for name, _ in imported(log)]
    every = {f"test_{number}" for number in range(8)}
    until_all_started = next(
        started[:end] for end in range(len(started) + 1) if set(started[:end]) == every
    )
    assert len(until_all_started) == 8, started


def test_a_peer_that_dies_loses_only_its_current_batch(project, monkeypatch, tmp_path):
    """A peer that dies loses only its current batch; another peer picks it up."""
    log = tmp_path / "imported"
    monkeypatch.setenv("IMPORTED", str(log))
    monkeypatch.setenv("DIED", str(tmp_path / "died"))
    suite(project)
    project.write(
        "test_1.py",
        """
        import os
        from pathlib import Path

        with Path(os.environ["IMPORTED"]).open("a") as log:
            log.write(f"test_1 {os.getpid()}\\n")


        def test_a():
            died = Path(os.environ["DIED"])
            if not died.exists():
                died.write_text("once")
                os._exit(3)
            record()
        """,
    )

    assert peers(project) == (0, 4)

    runs = [name for name, _ in imported(log)]
    assert sorted(runs) == ["test_0", "test_1", "test_1", "test_2", "test_3"]


def test_peer_memory_does_not_grow_with_the_size_of_the_suite(
    project, monkeypatch, tmp_path
):
    """Peer memory does not grow with the size of the suite."""
    project.write(
        "conftest.py",
        """
        import os
        import resource
        from pathlib import Path


        def pytest_sessionfinish(session):
            if session.config.getoption("testtorrent_peers"):
                return
            peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            with Path(os.environ["PEAKS"]).open("a") as log:
                log.write(f"{peak}\\n")
        """,
    )

    def largest_peer(files, name):
        log = tmp_path / name
        monkeypatch.setenv("PEAKS", str(log))
        for number in range(files):
            project.write(
                f"{name}/test_{name}_{number}.py",
                f"HELD = bytearray({1 << 20})\n\n\ndef test_a():\n    pass\n",
            )
        assert (
            project.run("--testtorrent-peers", "2", "--testtorrent-batch", "2", name)[0]
            == 0
        )
        return max(map(int, log.read_text().split()))

    # Sixty more files of 1 MB each would add 60 MB to a peer that held them all.
    small = largest_peer(4, "small")
    large = largest_peer(64, "large")
    unit = 1 if sys.platform == "darwin" else 1024
    assert (large - small) * unit < 20 << 20, (small, large)
