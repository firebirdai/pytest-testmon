"""A loopback graph API 1.2 service with the real service's applicability rules.

An accepted answer applies to a later run only if every input node on the bound
question is part of that run's input root, or has a pinned source witness there.
A group counts when the input holds it, or when every input below it counts.
Witnesses are direct edges of the dependencies node.
Fragments are keyed by the declaration.
"""

import json
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from time import sleep
from threading import RLock, Thread
from urllib.parse import urlsplit

from testmon.graph import Node


class GraphService:
    def __init__(self):
        self.lock = RLock()
        self.requests = Counter()
        self.nodes = {}
        self._reachable = {}
        self._planned = {}
        self.runs = {}
        self.refinements = {}
        self.decisions = {}
        self.generation = 0
        self.reservations = []
        # Who started each question, and the streams already told of it.
        self.hints = {}
        self.told = set()
        self.verifies_groups = True
        self.refuses_completion = False
        # How many completions to refuse before accepting.
        self.refusals = 0
        self.rejects_observations = False
        # At completion, forget what the test bodies answered and refuse.
        self.withdraws = False
        self.lease_delay = 0
        # Send open runs, as the service's event feed does, what changed in their
        # plan: an answered goal leaves it for the question that answered it.
        self.streams = False
        # Leave an open run's whole test unfinished when a peer answers its body.
        self.holds_aggregates = False
        self.versions = 0
        self.version = "1.9.0"
        # (request name, nth such request, failure) and what has happened so far.
        self.outage = None
        self.seen = Counter()
        self.down = None
        # How many requests fail before the service is back, if it comes back.
        self.recovers_after = None
        # Bodies whose setup or cleanup did not pass, and which of the two.
        self.owed = {}
        service = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_arguments):
                pass

            def _serve(self):
                url = urlsplit(self.path)
                parts = url.path.strip("/").split("/")
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length)
                with service.lock:
                    down = service.fail(self.command, parts)
                if down == "hang":
                    sleep(3)
                if down in {"gone", "hang"}:
                    self.close_connection = True
                    return
                if down == "503":
                    self.reply(503, {"detail": "Retry the identical request."})
                    return
                if parts[0] == "openapi":
                    self.reply(200, {"info": {"version": service.version}})
                    return
                if parts[-1] == "events":
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    with service.lock:
                        event = (
                            service.activity(parts[2]) + service.news(parts[2])
                        ).encode()
                    self.send_header("Content-Length", str(len(event)))
                    self.end_headers()
                    self.wfile.write(event)
                    return
                with service.lock:
                    status, reply = service.handle(
                        self.command, parts[2:], json.loads(raw) if raw else None
                    )
                self.reply(status, reply)

            def reply(self, status, reply):
                encoded = json.dumps(reply).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)

            do_GET = do_PUT = do_POST = do_DELETE = _serve

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        Thread(target=self.server.serve_forever, daemon=True).start()

    def fail(self, method, parts):
        """Die at the nth request of one kind, and stay dead."""
        if self.down is None and self.outage is not None:
            if parts[0] == "openapi":
                name = "version"
            elif len(parts) == 3:
                name = "open" if method == "PUT" else "cancel"
            else:
                name = parts[3]
            self.seen[name] += 1
            wanted, nth, failure = self.outage
            if name == wanted and self.seen[name] == nth:
                self.down = failure
        down = self.down
        if down is not None and self.recovers_after is not None:
            self.recovers_after -= 1
            if self.recovers_after <= 0:
                self.down = self.outage = None
        return down

    def news(self, run_id):
        run = self.runs.get(run_id)
        if not self.streams or run is None or "shown" not in run:
            return ""
        before, since = run["shown"], run["version"]
        planned = self.plan(run_id, run)
        after = shown(planned)
        if self.holds_aggregates:
            for question, fragment in after.items():
                value = self.nodes[question].object["value"]
                if value.get("phase") == "aggregate" and fragment["state"] != "failed":
                    fragment["state"] = "blocked"
        changes = [
            {"type": "upsert", "question": question, "fragment": fragment}
            for question, fragment in after.items()
            if before.get(question) != fragment
        ] + [
            {"type": "remove", "question": question}
            for question in before
            if question not in after
        ]
        if not changes:
            return ""
        self.show(run, planned)
        delta = {"from": since, "version": run["version"], "changes": page(changes)}
        return f"id: {run['version']}\nevent: plan\ndata: {json.dumps(delta)}\n\n"

    def show(self, run, planned):
        """What this run now holds of its plan, and the version it holds it at."""
        run["shown"] = shown(planned)
        self.versions += 1
        run["version"] = planned["version"] = f"v{self.versions}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def handle(self, method, parts, body):
        if len(parts) > 1:
            self.requests[parts[1]] += 1
        run_id = parts[0]
        route = parts[1] if len(parts) > 1 else ""
        if not route:
            if method == "DELETE":
                for runs in self.hints.values():
                    runs.discard(run_id)
                return 200, {}
            self.runs[run_id] = {**body, "declared": set()}
            return 200, {"run": run_id, "input": body["input"], "state": "syncing"}
        run = self.runs[run_id]
        if route in {"exchanges", "observations"}:
            self._planned.clear()
        if route == "exchanges":
            if self.unreachable(run, body):
                return 404, {"error": "not_found"}
            return 200, self.exchange(body)
        if route == "plan":
            planned = self.plan(run_id, run)
            self.show(run, planned)
            return 200, planned
        if route == "attempts":
            planned = self._planned.get(run_id)
            if planned is None:
                planned = self._planned[run_id] = {
                    change["question"]
                    for change in self.plan(run_id, run)["changes"]["data"]
                }
            if any(
                self.chosen(run, item["question"]) not in planned
                for item in body["items"]
            ):
                return 404, {"error": "not_found"}
            return 201, self.attempts(run_id, run, body["items"])
        if (
            route == "observations"
            and self.rejects_observations
            and any(
                self.nodes[item["question"]].object["value"]["phase"] != "discovery"
                for item in body["items"]
            )
        ):
            return 422, {"detail": "Verify the pinned inputs."}
        if route == "observations":
            return 201, self.observations(run_id, run, body["items"])
        if self.withdraws:
            for key in tuple(self.decisions):
                if self.nodes[key[1]].object["value"].get("phase") == "body":
                    del self.decisions[key]
        if self.refuses_completion or self.withdraws or self.refusals:
            self.refusals = max(0, self.refusals - 1)
            return 409, {"detail": "Reconcile required work."}
        # As the service does: nothing left to answer, and the verdict says so.
        planned = self.plan(run_id, run)
        summary = planned["summary"]
        unfinished = [
            change["question"]
            for change in planned["changes"]["data"]
            if change["fragment"]["state"] in {"discover", "blocked", "runnable"}
            and not self.moot(run_id, run, change["question"])
        ]
        if unfinished or (body["outcome"] == "pass") != (summary["failed"] == 0):
            return 409, {"detail": "Reconcile required work."}
        return 200, {"state": "finished"}

    def unreachable(self, run, body):
        """The service refuses an upload nothing in the request leads to."""
        offered = {entry["id"]: entry["node"] for entry in body["objects"]}
        unmet = {ident for ident in offered if ident not in self.nodes}
        pending = [run["input"], run["goals"], *body["roots"]]
        seen = set()
        while pending and unmet:
            ident = pending.pop()
            if ident in seen:
                continue
            seen.add(ident)
            unmet.discard(ident)
            if ident in offered:
                pending.extend(edge["target"] for edge in offered[ident]["edges"])
            elif ident in self.nodes:
                pending.extend(target for _, target in self.nodes[ident].edges)
        return bool(unmet)

    def exchange(self, body):
        for entry in body["objects"]:
            value = entry["node"]
            node = Node.create(
                value["kind"],
                value["value"],
                [(edge["role"], edge["target"]) for edge in value["edges"]],
            )
            assert node.id == entry["id"], "object does not match its address"
            self.nodes[node.id] = node
        pending, seen, needs = list(body["roots"]), set(), []
        while pending:
            ident = pending.pop()
            if ident in seen:
                continue
            seen.add(ident)
            if ident not in self.nodes:
                needs.append(ident)
            else:
                pending.extend(target for _, target in self.nodes[ident].edges)
        changes = [{"type": "need", "id": ident} for ident in needs]
        if not needs:
            changes += [{"type": "accepted", "id": ident} for ident in body["roots"]]
            changes += [
                {"type": "object", "id": ident, "node": self.nodes[ident].object}
                for ident in body["want"]
            ]
        return {"complete": not needs, "changes": page(changes)}

    def reachable(self, root):
        """Everything under an immutable root, cached once it is all uploaded."""
        if root in self._reachable:
            return self._reachable[root]
        pending, seen = [root], set()
        while pending:
            ident = pending.pop()
            if ident not in seen:
                seen.add(ident)
                if ident in self.nodes:
                    pending.extend(target for _, target in self.nodes[ident].edges)
        if seen <= self.nodes.keys():
            self._reachable[root] = seen
        return seen

    def leaves(self, root):
        for role, target in self.nodes[root].edges:
            if role.startswith("page:"):
                yield from self.leaves(target)
            else:
                yield role, target

    def pins(self, pinned, question, dependencies):
        # As the service does: a large dependencies group is split into pages.
        witnesses = dict(self.leaves(dependencies)) if dependencies else {}

        def holds(target):
            consumed = self.nodes[target]
            kind = consumed.object["kind"]
            if kind not in {"input", "group"} or target in pinned:
                return True
            if kind == "group":
                if not self.verifies_groups:
                    return True
                return all(holds(member) for _, member in consumed.edges)
            slot = consumed.object["value"]["slot"]
            return witnesses.get(f"source:{slot}") in pinned

        for role, target in question.edges:
            if role == "scope:runtime" and target not in pinned:
                return False
            if not role.startswith("requires:") and not holds(target):
                return False
        return True

    def decision_key(self, run_id, run, question):
        local = any(role == "scope:runtime" for role, _ in question.edges)
        return (run_id if local else run["environment"], question.id)

    def chosen(self, run, ident):
        """The bound question the plan shows for a declaration."""
        known = self.refinements.get((run["environment"], ident))
        if known and self.pins(
            self.reachable(run["input"]), self.nodes[known[0]], known[1]
        ):
            return known[0]
        return ident

    def answer(self, run_id, run, ident):
        """The verdict and output for a declaration in this run, or why there is none."""
        known = self.refinements.get((run["environment"], ident))
        bound, dependencies = known or (ident, None)
        question = self.nodes[bound]
        if not self.pins(self.reachable(run["input"]), question, dependencies):
            return "discover", None
        if question.object["value"]["phase"] == "aggregate":
            outcomes = []
            for role, target in question.edges:
                if not role.startswith("requires:") or self.dormant(
                    run_id, run, target
                ):
                    continue
                outcomes.append(self.answer(run_id, run, target)[0])
            if "failed" in outcomes:
                return "failed", None
            done = all(state == "satisfied" for state in outcomes)
            return ("satisfied" if done else "blocked"), None
        body = dict(question.edges).get("demand:body")
        if body and self.answer(run_id, run, body)[0] != "satisfied":
            return "runnable", None
        decision = self.decisions.get(self.decision_key(run_id, run, question))
        if decision is None or decision[0] not in {"pass", "fail"}:
            return "runnable", None
        return ("satisfied" if decision[0] == "pass" else "failed"), decision[1]

    def dormant(self, run_id, run, ident):
        """Setup and cleanup need no run when their body is already answered.

        Unless their own evidence exists and no longer holds.
        """
        body = dict(self.nodes[ident].edges).get("demand:body")
        if body is None or self.owed.get((run["environment"], body)):
            return False
        known = self.refinements.get((run["environment"], ident))
        if known and not self.pins(
            self.reachable(run["input"]), self.nodes[known[0]], known[1]
        ):
            return False
        return self.answer(run_id, run, body)[0] == "satisfied"

    def moot(self, run_id, run, ident):
        """Setup and cleanup of a failed body are leased, but not waited for."""
        body = dict(self.nodes[ident].edges).get("demand:body")
        return bool(body) and self.answer(run_id, run, body)[0] == "failed"

    def plan(self, run_id, run):
        wanted = [target for _, target in self.leaves(run["goals"])]
        fragments, seen = [], set()
        while wanted:
            ident = wanted.pop()
            if ident in seen or ident not in self.nodes:
                continue
            seen.add(ident)
            state, answer = self.answer(run_id, run, ident)
            if self.dormant(run_id, run, ident):
                state, answer = "satisfied", None
            bound = self.chosen(run, ident)
            fragment = {"question": bound, "state": state, "dependencies": bound}
            if answer:
                fragment["answer"] = answer
                output = self.nodes[answer]
                if output.object["value"].get("type") == "question-group":
                    goals = output.object["value"]["digest"]
                    wanted.extend(target for _, target in self.leaves(goals))
            if state in {"discover", "runnable"} and self.peer_started(run_id, bound):
                fragment["active"] = True
            fragments.append(
                {"type": "upsert", "question": bound, "fragment": fragment}
            )
        return {
            "input": run["input"],
            "version": "v",
            "eventCursor": "e",
            "summary": {
                state: sum(change["fragment"]["state"] == state for change in fragments)
                for state in ("discover", "blocked", "runnable", "satisfied", "failed")
            },
            "changes": page(fragments),
        }

    def peer_started(self, run_id, question):
        return bool(self.hints.get(question, set()) - {run_id})

    def activity(self, run_id):
        events = []
        for question in self.hints:
            if (run_id, question) in self.told:
                continue
            if self.peer_started(run_id, question):
                self.told.add((run_id, question))
                data = {"question": question, "expiresAt": "2099-01-01T00:00:00Z"}
                events.append(
                    f"id: a{len(self.told)}\nevent: activity\n"
                    f"data: {json.dumps(data)}\n\n"
                )
        return "".join(events)

    def attempts(self, run_id, run, items):
        sleep(self.lease_delay)
        receipts = []
        for item in items:
            ident = item["question"]
            self.reservations.append((run_id, self.nodes[ident]))
            state, _ = self.answer(run_id, run, ident)
            # An answered question is still leased, so that a run which executes
            # it anyway can report what it saw as a newer attempt.
            if state == "satisfied" or self.dormant(run_id, run, ident):
                self.generation += 1
                receipts.append(
                    {
                        "attempt": item["attempt"],
                        "disposition": "already answered",
                        "generation": self.generation,
                    }
                )
                continue
            self.generation += 1
            self.hints.setdefault(ident, set()).add(run_id)
            receipts.append(
                {
                    "attempt": item["attempt"],
                    "disposition": "start",
                    "generation": self.generation,
                }
            )
        return page(receipts)

    def observations(self, run_id, run, items):
        receipts = []
        for item in items:
            evidence = self.nodes[item["evidence"]]
            edges = dict(evidence.edges)
            question = self.nodes[item["question"]]
            disposition = "applied"
            if not self.pins(
                self.reachable(run["input"]), question, edges["dependencies"]
            ):
                disposition = "rediscover"
            else:
                outcome = evidence.object["value"]["outcome"]
                if body := dict(question.edges).get("demand:body"):
                    owing = self.owed.setdefault((run["environment"], body), set())
                    phase = question.object["value"]["phase"]
                    (owing.discard if outcome == "pass" else owing.add)(phase)
                outputs = [
                    target
                    for role, target in evidence.edges
                    if role.startswith("output:")
                ]
                self.decisions[self.decision_key(run_id, run, question)] = (
                    outcome,
                    outputs[0],
                )
                if outcome != "inconclusive":
                    self.refinements[run["environment"], edges["declaration"]] = (
                        question.id,
                        edges["dependencies"],
                    )
            receipts.append({"attempt": item["attempt"], "disposition": disposition})
        return page(receipts)


def shown(planned):
    return {
        change["question"]: change["fragment"] for change in planned["changes"]["data"]
    }


def page(data):
    return {"data": data, "meta": {"nextCursor": None}}
