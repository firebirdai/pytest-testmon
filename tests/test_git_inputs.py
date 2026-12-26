import subprocess

from testmon.file_inputs import active_files, git_tracked_paths, input_identity


def test_git_membership_tracks_matching_index_entries_and_not_their_contents(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    root = tmp_path.resolve()
    initial = root / "Dockerfile"
    initial.write_text("FROM scratch\n")
    subprocess.run(["git", "add", "--", initial.name], cwd=root, check=True)
    (root / "new dir").mkdir()
    nested = root / "new dir" / "Dockerfile"
    nested.write_text("FROM scratch\n")
    observed = {}
    token = active_files.set((root, observed))
    try:
        assert git_tracked_paths(root, "Dockerfile", "**/Dockerfile") == [initial]
    finally:
        active_files.reset(token)

    ((name, identity),) = observed.items()
    assert input_identity(root, name) == identity
    initial.write_text("FROM scratch\n# Content is an independent input.\n")
    subprocess.run(["git", "add", "--", initial.name], cwd=root, check=True)
    assert input_identity(root, name) == identity

    nonmatching = root / "unrelated"
    nonmatching.touch()
    subprocess.run(["git", "add", "--", nonmatching.name], cwd=root, check=True)
    assert input_identity(root, name) == identity

    subprocess.run(
        ["git", "add", "--", str(nested.relative_to(root))], cwd=root, check=True
    )
    assert input_identity(root, name) != identity
    assert git_tracked_paths(root, "Dockerfile", "**/Dockerfile") == [initial, nested]

    subprocess.run(
        ["git", "rm", "--cached", "--", str(nested.relative_to(root))],
        cwd=root,
        check=True,
        capture_output=True,
    )
    assert input_identity(root, name) == identity


def test_git_membership_identity_fails_closed_for_an_unavailable_checkout(tmp_path):
    name = '@testmon-git-paths-v1:[".",["Dockerfile"]]'
    assert input_identity(tmp_path, name) is None
    name = '@testmon-git-paths-v1:["../other",["Dockerfile"]]'
    assert input_identity(tmp_path, name) is None
