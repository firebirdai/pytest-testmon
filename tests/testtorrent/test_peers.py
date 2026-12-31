"""The behaviours of ``features/peers``, named by their sentences in docs/client.md."""

import sys
import time

from tests.testtorrent.modules import logged, suite

PEERS = ("--testtorrent-peers", "2", "--testtorrent-batch", "1")


def test_a_peer_imports_only_the_files_it_runs(checkout, imported):
    suite(checkout)

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert sorted(n for n, _ in imported()) == ["test_0", "test_1", "test_2", "test_3"]


def test_two_peers_never_both_start_a_file_while_another_file_is_unstarted(
    checkout, imported
):
    for number in range(8):
        checkout.write(
            f"test_{number}.py",
            logged(f"test_{number}", "    import time\n\n    time.sleep(2)"),
        )
    checkout.commit()
    one = ("--testtorrent-peers", "1", "--testtorrent-batch", "1")
    first = checkout.start(*one)
    deadline = time.monotonic() + 30
    started = []
    while not started:
        assert time.monotonic() < deadline and first.poll() is None
        time.sleep(0.05)
        started = imported()
    second = checkout.start(*one)
    outputs = [process.communicate(timeout=90)[0] for process in (first, second)]

    assert [first.returncode, second.returncode] == [0, 0], outputs
    names = [n for n, _ in started + imported()]
    every = {f"test_{n}" for n in range(8)}
    until_all = next(
        names[:end] for end in range(len(names) + 1) if set(names[:end]) == every
    )
    assert len(until_all) == 8, names


def test_a_file_already_answered_is_imported_by_nobody(checkout, imported):
    suite(checkout)
    assert checkout.run(*PEERS) == (0, 4), checkout.output
    imported()

    assert checkout.run(*PEERS) == (0, 0), checkout.output

    assert imported() == []


def test_a_peer_that_dies_loses_only_its_current_batch(
    checkout, imported, monkeypatch, tmp_path
):
    monkeypatch.setenv("DIED", str(tmp_path / "died"))
    suite(checkout)
    checkout.write(
        "test_1.py",
        logged(
            "test_1",
            '    died = Path(os.environ["DIED"])\n'
            "    if not died.exists():\n"
            '        died.write_text("once")\n'
            "        os._exit(3)\n"
            "    record()",
        ),
    )

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert sorted(n for n, _ in imported()) == [
        "test_0",
        "test_1",
        "test_1",
        "test_2",
        "test_3",
    ]


def test_a_peer_process_ends_after_its_batch_so_memory_never_carries_over(
    checkout, imported
):
    suite(checkout)

    assert checkout.run(*PEERS) == (0, 4), checkout.output

    assert len({pid for _, pid in imported()}) == 4


def test_peer_memory_does_not_grow_with_the_size_of_the_suite(
    checkout, monkeypatch, tmp_path
):
    checkout.write(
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
            checkout.write(
                f"{name}/test_{name}_{number}.py",
                f"HELD = bytearray({1 << 20})\n\n\ndef test_a():\n    pass\n",
            )
        arguments = ("--testtorrent-peers", "2", "--testtorrent-batch", "2", name)
        assert checkout.run(*arguments)[0] == 0, checkout.output
        return max(map(int, log.read_text().split()))

    # Sixty more files of 1 MB each would add 60 MB to a peer that held them all.
    small = largest_peer(4, "small")
    large = largest_peer(64, "large")
    unit = 1 if sys.platform == "darwin" else 1024
    assert (large - small) * unit < 20 << 20, (small, large)
