"""Each line of model §6; one function per line, every count held against new or found against asked."""

from collections.abc import Mapping


def root(held: int, new: int) -> str:
    return f"root: {held:,} facts held, {new:,} new"


def questions(found: int, to_ask: int) -> str:
    return f"questions: {found:,} found, {to_ask:,} to ask"


def found_failure(name: str, report: str) -> str:
    head = f"FAILED {name}  (found: failed under this root)"
    return f"{head}\n{report}" if report else head


def not_shared(reasons: Mapping[str, int]) -> str:
    ordered = sorted(reasons.items(), key=lambda item: (-item[1], item[0]))
    detail = ", ".join(f"{count:,} {reason}" for reason, count in ordered)
    return f"not shared: {sum(reasons.values()):,} ({detail})"


def duplicates(starts: int) -> str:
    return f"duplicate starts: {starts:,}"


def last(found: int, asked: int, new: int, facts: int) -> str:
    return f"{found:,} found, {asked:,} asked ({new:,} facts new of {facts:,})"


def failure(peer: int, question: str, reason: str) -> str:
    about = f", question {question}" if question else ""
    return f"ERROR peer {peer}{about}: {reason}"


def disagreement(peer: int, question: str) -> str:
    return failure(peer, question, "disagreement: this duplicate failed, the standing answer passes")


def refusal(reason: str) -> str:
    return f"ERROR testtorrent: {reason}"


def no_file_trace() -> str:
    return "testtorrent: no file trace, so every question is asked, nothing is shared and nothing is sent"


def another_runner() -> str:
    return "testtorrent: the peers are the parallelism; drop -n"


def unset(variable: str) -> str:
    return f"testtorrent: {variable} is unset"


def not_sharing(mode: str) -> str:
    return f"testtorrent: --{mode} shares nothing and sends nothing"
