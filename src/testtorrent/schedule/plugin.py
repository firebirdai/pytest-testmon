"""Registers the worker and the controller; without a store address neither is registered."""

import platform
import random
from pathlib import Path

import pytest

from testtorrent.environment import environment
from testtorrent.selection_testmon import Selection

from .controller import Controller, Recorder, read_key
from .decision import name_of_collection
from .settings import Settings, take_settings
from .store import ProofVerdict, Store
from .worker import Worker

@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    """Register the controller, the worker or both, only in a process that is part of a job."""
    given = getattr(config, "workerinput", None)
    # A worker is handed the settings; any other process takes them from its environment, once.
    settings = take_settings() if given is None else given.get("testtorrent_settings")
    if settings is None:
        return
    option, controller = config.option, None
    if given is None:
        controller = Controller(settings)
        config.pluginmanager.register(controller, "testtorrent-controller")
        if getattr(option, "numprocesses", None) or getattr(option, "dist", "no") != "no":
            return
    else:
        # An xdist worker starts `uname` and `file` to describe itself. Both answers are cached,
        # so asking first keeps that start out of the shared window.
        platform.platform()
        platform.processor()
    store = Store(settings["address"], read_key(settings["key_file"]), settings["job"], "worker")
    worker = Worker(settings, store)
    config.pluginmanager.register(worker, "testtorrent-run")
    config.pluginmanager.register(Collection(config, settings, worker, controller), "testtorrent-collection")


class Collection:
    """The collection of a process that runs tests: order the files, then hand over what was found.

    The controller hears of passed collections in a worker no other way: the runner forwards only failed
    reports, and its node collection hook gives ids after deselection. So a worker puts each file's
    collection on the report of its first selected test.
    """

    _KEY = pytest.StashKey[tuple[str, list[str]]]()

    def __init__(self, config, settings: Settings, worker: Worker, controller: Controller | None):
        self.config, self.settings = config, settings
        self.worker, self.controller = worker, controller
        self.recorder = Recorder(config)

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection(self, session):
        """Decide which files to leave out, or take the controller's decision."""
        if self.controller is None:
            self.worker.left_out = frozenset(self.config.workerinput.get("testtorrent_left_out", ()))
        else:
            self.controller.decide()
            self.worker.left_out = self.controller.left_out

    def pytest_itemcollected(self, item):
        if self.controller is not None:
            self.controller.items += 1
        self.recorder.item(item)

    def pytest_collectreport(self, report):
        self.recorder.report(report)

    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        """Order whole files by a shuffle seeded with the job name: a pure function of it."""
        files: dict[Path, list] = {}
        for item in items:
            files.setdefault(item.path, []).append(item)
        order = sorted(files)
        random.Random(self.settings["job"]).shuffle(order)  # each job its own order; a file stays whole
        items[:] = [item for path in order for item in files[path]]

    def pytest_collection_finish(self, session):
        if self.config.option.collectonly:
            return
        root = str(self.config.rootpath)
        engine = self.worker.engine = Selection(root, environment(root))
        proofs = self.recorder.proofs(engine)
        if self.controller is not None:
            self.controller.collected(proofs, self.recorder.ids)
        else:
            content = {p.test: p.fingerprint for p in proofs if p.verdict == ProofVerdict("passed")}
            for item in session.items:
                path = item.nodeid.split("::")[0]
                if (name := name_of_collection(path)) in content:
                    item.stash[self._KEY] = content.pop(name), self.recorder.ids[path]
        self.recorder.forget()

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        report = yield
        if report.when == "setup" and self._KEY in item.stash:
            report.testtorrent_file = list(item.stash[self._KEY])
        return report
