import subprocess

import pytest

from testmon.consumption import FILE_INPUT_PREFIX, active_files, input_identity
from testmon.consumption.files import git_tracked_paths
from testmon.consumption import OPAQUE, enable_runtime_audit


def test_git_membership_preserves_the_audit_for_unowned_subprocesses(tmp_path):
    root = tmp_path.resolve()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    dockerfile = root / "Dockerfile"
    dockerfile.write_text("FROM scratch\n")
    subprocess.run(["git", "add", "--", dockerfile.name], cwd=root, check=True)
    observed = {}
    previous = active_files.set((root, observed))
    restore_audit = enable_runtime_audit()
    try:
        assert git_tracked_paths(root, "Dockerfile*") == [dockerfile]
        ((name, digest),) = observed.items()
        assert digest is not None
        subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "ls-files",
                "-z",
                "--",
                "Dockerfile*",
            ],
            cwd=root,
            stdout=subprocess.PIPE,
            check=True,
        )
        assert OPAQUE in observed
    finally:
        restore_audit()
        active_files.reset(previous)

    extra = root / "Dockerfile.new"
    extra.write_text("FROM scratch\n")
    assert input_identity(root, name) == digest
    dockerfile.write_text("FROM mirror.gcr.io/library/python\n")
    assert input_identity(root, name) == digest
    subprocess.run(["git", "add", "--", extra.name], cwd=root, check=True)
    assert input_identity(root, name) != digest
    subprocess.run(
        ["git", "rm", "--cached", "--", extra.name],
        cwd=root,
        check=True,
        capture_output=True,
    )
    assert input_identity(root, name) == digest


def test_git_query_keeps_other_io_in_the_same_scope(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    side_input = root / "side-input"
    side_input.write_text("a different read")
    run_git = subprocess.check_output

    def launch_with_extra_io(command, **kwargs):
        side_input.read_bytes()
        subprocess.run(
            ["git", "--version"], cwd=root, check=True, stdout=subprocess.PIPE
        )
        return run_git(command, **kwargs)

    monkeypatch.setattr(subprocess, "check_output", launch_with_extra_io)
    observed = {}
    previous = active_files.set((root, observed))
    restore_audit = enable_runtime_audit()
    try:
        assert git_tracked_paths(root, "Dockerfile") == []
        assert observed[FILE_INPUT_PREFIX + side_input.name]
        assert OPAQUE in observed
        monkeypatch.undo()
        del observed[OPAQUE]
        with pytest.raises(subprocess.CalledProcessError):
            git_tracked_paths(root, ":(invalid)Dockerfile")
        assert observed[OPAQUE] is None
    finally:
        restore_audit()
        active_files.reset(previous)
