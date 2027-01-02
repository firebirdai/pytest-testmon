"""The job command is installed as a console script."""

from importlib.metadata import entry_points

from testtorrent import job


def test_the_console_script_entry_point_resolves_to_the_job_command():
    (script,) = entry_points(group="console_scripts", name="testtorrent-job")
    assert script.load() is job.cli
