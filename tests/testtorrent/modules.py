"""Source for test files that log their own import."""


def logged(name, body="    record()"):
    return f"""
import os
from pathlib import Path

with Path(os.environ["IMPORTED"]).open("a") as log:
    log.write(f"{name} {{os.getpid()}}\\n")


def test_a():
{body}
"""


def suite(checkout, count=4):
    for number in range(count):
        checkout.write(f"test_{number}.py", logged(f"test_{number}"))
