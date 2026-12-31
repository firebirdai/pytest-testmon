"""Which real servers hide a setup or cleanup whose own evidence no longer holds."""

import pytest

from testmon.http import ApiSession

OLD_SERVERS = ("1.8.0", "1.9.0")


@pytest.fixture
def current_server(project):
    if project.service:
        return
    version = ApiSession(project.url, "unused", 10).api_version()
    if version in OLD_SERVERS:
        pytest.skip(f"server {version} hides a setup or cleanup that must run again")
