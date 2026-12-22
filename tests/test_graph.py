import json
import os
import sqlite3
import subprocess
import sys

import pytest

pytest.importorskip("langgraph")
from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: E402

from proofline.audit import AuditLog  # noqa: E402
from proofline.casepkg import build_package  # noqa: E402
from proofline.clock import DeterministicClock  # noqa: E402
from proofline.contracts import ReviewDecision  # noqa: E402
from proofline.graph import GraphInvestigation  # noqa: E402
from proofline.investigation import Investigation  # noqa: E402
from proofline.narrator import SimulatedFaultyNarrator, TemplateNarrator  # noqa: E402

CASE = "CASE-RISK-2026-0001"
LINK = tuple({"tool": "list_invoices", "entity_id": e, "role": "any"} for e in ("E021", "E022"))


def decision(kind, reviewer="reviewer-01", requests=()):
    return ReviewDecision(CASE, kind, reviewer, "because", requests, "t")


@pytest.fixture
def process(db_path, tmp_path):
    """Each call builds everything anew, as a new process would, over the same files."""
    savers = []

    def build(narrator=None):
        clock = DeterministicClock()
        manager = SqliteSaver.from_conn_string(str(tmp_path / "checkpoints.db"))
        savers.append(manager)
        inv = Investigation(db_path, AuditLog(str(tmp_path / "graph-audit.db"), clock), clock, narrator)
        return GraphInvestigation(inv, manager.__enter__())

    yield build
    for manager in savers:
        manager.__exit__(None, None, None)


def comparable(case, audit):
    pkg = build_package(case, audit)
    pkg.pop("audit"), pkg.pop("generated_at")
    for item in pkg["evidence"]:
        item.pop("retrieved_at")
    for d in pkg["gateway_decisions"]:
        d.pop("checked_at")
    return json.loads(json.dumps(pkg))


def test_graph_and_state_machine_produce_the_same_case(process, db_path, audit, clock, risk):
    plain = Investigation(db_path, audit, clock, SimulatedFaultyNarrator())
    v1 = plain.run(risk)
    graph = process(SimulatedFaultyNarrator())
    state = graph.start(risk)
    assert comparable(graph.case(state), graph.inv.audit) == comparable(v1, audit)
    v2 = plain.review(v1, decision("request_evidence", requests=LINK))
    state = graph.decide(decision("request_evidence", requests=LINK))
    assert comparable(graph.case(state), graph.inv.audit) == comparable(v2, audit)


def test_the_review_can_happen_in_another_process(process, risk):
    assert process().start(risk)["status"] == "PENDING_REVIEW"
    state = process().decide(decision("request_evidence", requests=LINK))
    assert state["version"] == 2 and state["scope"] == ["E017", "E021", "E022"]
    last = process()
    assert last.decide(decision("approve"))["status"] == "APPROVED"
    events = [r["event"] for r in last.inv.audit.records()]
    assert events.count("case_opened") == 1 and events.count("case_restored") == 2
    assert last.inv.audit.verify() == (True, None)
    calls = [json.loads(r["payload"])["call_id"] for r in last.inv.audit.records() if r["event"] == "tool_decision"]
    assert len(calls) == len(set(calls))


def test_a_case_survives_a_crash_in_the_middle(process, risk):
    class Dies:
        def draft(self, *args):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        process(Dies()).start(risk)
    graph = process(TemplateNarrator())
    collected = [r for r in graph.inv.audit.records() if r["event"] == "tool_decision"]
    state = graph.resume(CASE)
    assert state["status"] == "PENDING_REVIEW" and len(graph.case(state).claims) == 9
    assert len([r for r in graph.inv.audit.records() if r["event"] == "tool_decision"]) == len(collected)


def test_a_denied_reviewer_leaves_the_case_waiting(process, risk):
    graph = process()
    graph.start(risk)
    with pytest.raises(PermissionError):
        graph.decide(decision("approve", reviewer="agent-01"))
    assert graph.state(CASE)["status"] == "PENDING_REVIEW"
    assert graph.inv.audit.records()[-1]["event"] == "review_denied"
    assert graph.decide(decision("reject"))["status"] == "CLOSED"


def test_a_finished_or_running_case_is_not_started_or_decided_twice(process, risk):
    graph = process()
    graph.start(risk)
    with pytest.raises(ValueError, match="already has a checkpoint"):
        graph.start(risk)
    graph.decide(decision("approve"))
    with pytest.raises(ValueError, match="not waiting"):
        graph.decide(decision("reject"))
    with pytest.raises(ValueError, match="nothing left"):
        graph.resume(CASE)


def test_draft_rounds_are_capped(process, risk):
    class Stubborn(SimulatedFaultyNarrator):
        def draft(self, findings, store, risk, feedback=None):
            return super().draft(findings, store, risk, None)

    graph = process(Stubborn())
    case = graph.case(graph.start(risk))
    assert len(case.draft_rounds) == 3 and len(case.withheld) == 2


def test_checkpoints_hold_no_pickles(process, risk, tmp_path):
    process().start(risk)
    c = sqlite3.connect(tmp_path / "checkpoints.db")
    kinds = {r[0] for r in c.execute("SELECT type FROM checkpoints UNION SELECT type FROM writes")}
    assert kinds and not any("pickle" in str(k) for k in kinds)


def test_cli_runs_a_case_across_real_processes(tmp_path):
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)}

    def run(*args):
        return subprocess.run([sys.executable, "-m", "proofline", "case", *args, "--out", str(tmp_path / "c")],
                              capture_output=True, text=True, encoding="utf-8", env=env)

    assert "PENDING_REVIEW" in run("start").stdout
    assert run("start").returncode == 1
    assert run("decide", "--decision", "approve", "--reviewer", "agent-01").returncode == 1
    assert "E017, E021, E022" in run("decide", "--decision", "request_evidence").stdout
    assert "APPROVED" in run("decide", "--decision", "approve").stdout
    assert (tmp_path / "c" / "case_v2.md").exists()
