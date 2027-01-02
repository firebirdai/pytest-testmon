"""The job command is installed as a console script."""

from importlib.metadata import entry_points
from xml.etree import ElementTree

from testtorrent import job


def test_the_console_script_entry_point_resolves_to_the_job_command():
    (script,) = entry_points(group="console_scripts", name="testtorrent-job")
    assert script.load() is job.cli


def hold_the_second_test_once(store):
    handle, held = store.handle, []

    def answer(path, body, key):
        if not held and path == "/claim" and any(q["test"] == "test_a.py::test_two" for q in body["questions"]):
            held.append(True)
            return 200, {"granted": [False] * len(body["questions"])}
        return handle(path, body, key)

    store.handle = answer


def cases(report):
    """Per test of one JUnit file: "run", or the message of its skip."""
    found = {}
    for case in ElementTree.parse(report).iter("testcase"):
        skipped = case.find("skipped")
        found[case.get("name")] = "run" if skipped is None else skipped.get("message")
    return found


def test_j1_the_pass_number_replaces_the_text_pass_so_each_pass_writes_its_own_files(project, store):
    hold_the_second_test_once(store)
    process = project.start("--junit-xml=report-{pass}.xml", "-o", "junit_suite_name={other}", module="testtorrent.job")
    out = process.communicate(timeout=120)[0]
    assert process.returncode == 0, out
    assert sorted(p.name for p in project.root.glob("*.xml")) == ["report-1.xml", "report-2.xml"], out
    first, second = (cases(project.root / f"report-{n}.xml") for n in (1, 2))
    assert first == {"test_one": "run", "test_two": "held elsewhere"}
    assert second == {"test_one": "by proof", "test_two": "run"}
    assert 'name="{other}"' in (project.root / "report-2.xml").read_text()


def test_j1_arguments_without_the_text_pass_are_passed_unchanged(monkeypatch):
    given = ["-k", "{other}", "--junit-xml=report.xml", "{}", "{0}"]
    codes, calls = iter([job.WORK_REMAINS, 0]), []
    monkeypatch.setattr(job.subprocess, "call", lambda command: calls.append(command[3:]) or next(codes))
    assert job.main(given) == 0
    assert calls == [given, given]
