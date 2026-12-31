"""Measure startup and summarize worker phases on the pytest controller."""

import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from time import monotonic, time_ns

import pytest

from testmon.db import DB


def start_tracing(config, start_time):
    if os.getenv("OTEL_SDK_DISABLED", "").lower() == "true":
        return None
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
            OTLPSpanExporter,
        )
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        from opentelemetry.trace import set_span_in_context
    except ImportError:
        return None

    provider = TracerProvider(shutdown_on_exit=False)
    config.add_cleanup(provider.shutdown)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(timeout=2)))
    tracer = provider.get_tracer("pytest-testmon")
    attributes = {
        key: os.environ[var]
        for key, var in (
            ("cicd.pipeline.run.id", "GITHUB_RUN_ID"),
            ("cicd.pipeline.task.name", "GITHUB_JOB"),
            ("github.run_attempt", "GITHUB_RUN_ATTEMPT"),
            ("vcs.repository.name", "GITHUB_REPOSITORY"),
        )
        if var in os.environ
    }
    root = tracer.start_span(
        "pytest.startup", attributes=attributes, start_time=start_time
    )
    timing = Startup(
        config.pluginmanager, tracer, root, set_span_in_context(root), attributes
    )
    if start_time is not None:
        timing.span("pytest.initial_configuration", start_time=start_time).end()
    timing.phase("testmon.environment")
    config.pluginmanager.register(timing)
    config.add_cleanup(timing.close)
    config.pluginmanager.register(WorkerTimings(timing))
    return timing


@dataclass
class PhaseWindow:
    started: int = field(default_factory=time_ns)
    seconds: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    longest: float = 0
    phase: str = ""
    case: str = ""

    def add(self, report):
        phase = report.when
        self.counts[phase] = self.counts.get(phase, 0) + 1
        self.seconds[phase] = self.seconds.get(phase, 0.0) + report.duration
        if report.duration > self.longest:
            self.longest = report.duration
            self.phase = phase
            # Parameter values may contain private inputs.
            self.case = report.nodeid.partition("[")[0]


class WorkerTimings:
    """Emit one interval per reporting worker, without retaining report objects."""

    def __init__(self, timing):
        self.timing = timing
        self.windows: dict[str, PhaseWindow] = {}

    def pytest_runtest_logreport(self, report):
        worker = getattr(report, "worker_id", "local")
        if worker not in self.windows:
            self.windows[worker] = PhaseWindow(
                started=int(report.start * 1_000_000_000)
            )
        window = self.windows[worker]
        window.add(report)
        if time_ns() - window.started >= 60_000_000_000:
            self.flush(worker)

    def flush(self, worker):
        window = self.windows.pop(worker, None)
        if window is None:
            return
        fields = {
            "worker": worker,
            "pytest.longest.phase": window.phase,
            "pytest.longest.case": window.case,
            "pytest.longest.seconds": window.longest,
        }
        for phase in ("setup", "call", "teardown"):
            fields[f"pytest.{phase}.reports"] = window.counts.get(phase, 0)
            fields[f"pytest.{phase}.seconds"] = window.seconds.get(phase, 0.0)
        self.timing.span("pytest.worker.phases", window.started, **fields).end()

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node):
        self.flush(node.gateway.id)

    def pytest_sessionfinish(self):
        for worker in tuple(self.windows):
            self.flush(worker)


class Startup:
    def __init__(self, manager, tracer, root, context, attributes):
        self.manager = manager
        self.tracer = tracer
        self.root = root
        self.context = context
        self.attributes = attributes
        self.started = monotonic()
        self.current = None
        self.workers = {}

    def span(self, name, start_time=None, **fields):
        return self.tracer.start_span(
            name,
            context=self.context,
            attributes={**self.attributes, **fields},
            start_time=start_time,
        )

    def phase(self, name):
        if self.current:
            self.current.end()
        self.current = self.span(name)
        self.progress(name)

    @contextmanager
    def rpc(self, method, headers, request_bytes):
        from opentelemetry.trace import SpanKind, set_span_in_context
        from opentelemetry.trace.propagation.tracecontext import (
            TraceContextTextMapPropagator,
        )

        parent = self.current if self.root is not None else None
        with self.tracer.start_as_current_span(
            "testmon.rpc",
            context=set_span_in_context(parent) if parent else None,
            kind=SpanKind.CLIENT,
            attributes={
                **self.attributes,
                "rpc.method": method,
                "http.request.body.size": request_bytes,
            },
            record_exception=False,
        ):
            carrier = headers.copy()
            TraceContextTextMapPropagator().inject(carrier)
            yield carrier

    def progress(self, event):
        print(
            f"Testmon startup trace={self.root.get_span_context().trace_id:032x} "
            f"+{monotonic() - self.started:.3f}s {event}",
            file=sys.stderr,
            flush=True,
        )

    def selected(self, data):
        backend = "local" if isinstance(data.db, DB) else "remote"
        self.attributes["testmon.backend"] = backend
        self.root.set_attribute("testmon.backend", backend)
        self.current.set_attribute("testmon.backend", backend)
        self.current.set_attribute("testmon.skipped_files", len(data.skip_files))
        self.phase("pytest.session_setup")
        self.progress(f"backend={backend}")

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_setupnodes(self, specs):
        self.root.set_attribute("pytest.workers", len(specs))
        self.phase("pytest.xdist")

    @pytest.hookimpl(tryfirst=True)
    def pytest_collection(self):
        if not self.workers:
            self.phase("pytest.collection")

    @pytest.hookimpl(optionalhook=True)
    def pytest_configure_node(self, node):
        self.workers[node] = self.span("pytest.worker.startup", worker=node.gateway.id)

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodeready(self, node):
        startup = self.workers.pop(node, None)
        if startup:
            startup.end()
        self.workers[node] = self.span(
            "pytest.worker.collection", worker=node.gateway.id
        )
        self.progress(f"{node.gateway.id} ready")

    @pytest.hookimpl(optionalhook=True, tryfirst=True)
    def pytest_xdist_node_collection_finished(self, node, ids):
        span = self.workers.pop(node, None)
        if span is None:
            return
        span.set_attribute("pytest.items", len(ids))
        span.end()
        self.progress(f"{node.gateway.id} collected {len(ids)} items")
        if not self.workers:
            self.phase("pytest.dispatch")

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node, error):
        if span := self.workers.pop(node, None):
            span.set_attribute("pytest.interrupted", True)
            span.end()

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logstart(self):
        if self.root is not None:
            self.span("pytest.first_test").end()
            self.progress("first test started")
            self.close()

    def close(self):
        if self.root is None:
            return
        self.manager.unregister(self)
        for span in self.workers.values():
            span.set_attribute("pytest.interrupted", True)
            span.end()
        self.workers.clear()
        self.current.end()
        self.root.end()
        self.root = None
