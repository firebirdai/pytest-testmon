from contextvars import ContextVar


reading_input = ContextVar("testmon_reading_input", default=False)
