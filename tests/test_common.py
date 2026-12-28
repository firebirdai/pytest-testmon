# pylint: disable=unused-argument
import json

from testmon.common import get_system_packages, git_primary_checkout

pytest_plugins = ("pytester",)


class TestMisc:
    def test_get_system_packages(self, monkeypatch):
        monkeypatch.setattr(
            "testmon.common.get_system_packages_raw", lambda: [("a", "1.2.3")]
        )
        assert get_system_packages() == "a 1.2.3"

    def test_get_system_packages_ignore(self):
        assert "pytest " not in get_system_packages(ignore={"pytest"})

    def test_primary_checkout_requires_a_matching_default_branch_push(
        self, tmp_path, monkeypatch
    ):
        event_path = tmp_path / "event.json"
        head = "a" * 40
        event_path.write_text(
            json.dumps(
                {
                    "after": head,
                    "ref": "refs/heads/trunk",
                    "repository": {"default_branch": "trunk"},
                }
            )
        )
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_path))
        monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
        assert git_primary_checkout(head)
        assert not git_primary_checkout("b" * 40)

        monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
        assert not git_primary_checkout(head)
