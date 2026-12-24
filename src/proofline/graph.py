"""The investigation as a LangGraph graph with durable checkpoints. Optional: needs
`pip install -e ".[graph]"`.

    collect -> validate -> analyze -> narrate -> verify -> package -> review
                                         ^          |                   |
                                         +-rejected-+     request_evidence -> collect

Every node calls a method of `Investigation`, so the graph adds no rules of its own. What it
adds is durability: the graph stops at `review` with `interrupt`, the state is on disk, and
the reviewer can answer hours later from another process.

The state holds plain JSON values only. The checkpoint file therefore needs no pickling, and
it can be read with any SQLite client.

A node that dies half way runs again from its start, so its audit records can appear twice.
The log then shows both attempts, which is what happened.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from proofline.contracts import Claim, EvidenceItem, Fact, Finding, GatewayDecision, ReviewDecision, RiskEvent
from proofline.evidence import EvidenceStore
from proofline.investigation import MAX_DRAFT_ROUNDS, Case, Investigation


class CaseState(TypedDict, total=False):
    risk: dict[str, Any]
    case_id: str
    version: int
    extra_calls: list[dict[str, Any]]
    scope: list[str]
    last_call_no: int
    evidence: list[dict[str, Any]]
    gateway_decisions: list[dict[str, Any]]
    validation: dict[str, Any]
    findings: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    draft_rounds: list[dict[str, Any]]
    generated_at: str
    status: str
    reviews: list[dict[str, Any]]
    review_error: str


def _risk(state: CaseState) -> RiskEvent:
    r = state["risk"]
    return RiskEvent(**{**r, "detection_evidence": tuple(r["detection_evidence"]),
                        "source_refs": tuple(r["source_refs"])})


def _claims(state: CaseState) -> list[Claim]:
    return [Claim(**{**c, "facts": [Fact(**f) for f in c["facts"]]}) for c in state["claims"]]


def _findings(state: CaseState) -> list[Finding]:
    return [Finding(**f) for f in state["findings"]]


class GraphInvestigation:
    """Runs one case per thread id. `start` returns when the case waits for a reviewer or ends."""

    def __init__(self, inv: Investigation, checkpointer: Any) -> None:
        self.inv = inv
        g = StateGraph(CaseState)
        for name in ("collect", "validate", "analyze", "narrate", "verify", "package", "review"):
            g.add_node(name, getattr(self, f"_{name}"))
        g.add_edge(START, "collect")
        g.add_edge("collect", "validate")
        g.add_edge("validate", "analyze")
        g.add_edge("analyze", "narrate")
        g.add_edge("narrate", "verify")
        g.add_conditional_edges("verify", self._after_verify, ["narrate", "package"])
        g.add_edge("package", "review")
        g.add_conditional_edges("review", self._after_review, ["review", "collect", END])
        self.app = g.compile(checkpointer=checkpointer)

    # -- public -----------------------------------------------------------------------
    def start(self, risk: RiskEvent) -> CaseState:
        case_id = f"CASE-{risk.risk_id}"
        if self.app.get_state(self._config(case_id)).values:
            raise ValueError(f"{case_id} already has a checkpoint; resume it instead")
        first: CaseState = {"risk": {**asdict(risk), "detection_evidence": list(risk.detection_evidence),
                                     "source_refs": list(risk.source_refs)},
                            "case_id": case_id, "version": 1, "extra_calls": [], "scope": [],
                            "last_call_no": 0, "reviews": [], "review_error": ""}
        self.app.invoke(first, self._config(case_id))
        return self.state(case_id)

    def resume(self, case_id: str) -> CaseState:
        """Continue a case whose process died between two checkpoints."""
        if not self.app.get_state(self._config(case_id)).next:
            raise ValueError(f"{case_id} has nothing left to run")
        self.app.invoke(None, self._config(case_id))
        return self.state(case_id)

    def decide(self, decision: ReviewDecision) -> CaseState:
        if self.state(decision.case_id).get("status") != "PENDING_REVIEW":
            raise ValueError(f"{decision.case_id} is not waiting for a reviewer")
        answer = {**asdict(decision), "requested_evidence": list(decision.requested_evidence)}
        self.app.invoke(Command(resume=answer), self._config(decision.case_id))
        state = self.state(decision.case_id)
        if state["review_error"]:
            raise PermissionError(state["review_error"])
        return state

    def state(self, case_id: str) -> CaseState:
        return self.app.get_state(self._config(case_id)).values

    def case(self, state: CaseState) -> Case:
        """Rebuild the `Case` object that the case package is made from."""
        claims, findings = _claims(state), _findings(state)
        return Case(state["case_id"], state["version"], _risk(state), state["scope"], self._store(state),
                    state["validation"], findings, [c for c in claims if c.status == "verified"],
                    [c for c in claims if c.status == "rejected"], state["draft_rounds"],
                    [GatewayDecision(**d) for d in state["gateway_decisions"]],
                    self.inv._suggest_requests(findings, state["validation"]), state["status"],
                    list(state["reviews"]), state["generated_at"])

    # -- nodes ------------------------------------------------------------------------
    def _collect(self, state: CaseState) -> CaseState:
        self._attach(state)
        store, decisions = self.inv.collect(state["case_id"], _risk(state), state["version"],
                                            state["extra_calls"])
        return {"evidence": [asdict(i) for i in store.items.values()],
                "gateway_decisions": [asdict(d) for d in decisions], "draft_rounds": [], "claims": [],
                "scope": sorted(self.inv.gateway.scope(state["case_id"])),
                "last_call_no": self.inv.last_call_no}

    def _validate(self, state: CaseState) -> CaseState:
        store = self._store(state)
        validation = self.inv.validate(state["case_id"], store, _risk(state))
        return {"validation": validation, "evidence": [asdict(i) for i in store.items.values()]}

    def _analyze(self, state: CaseState) -> CaseState:
        found = self.inv.analyze(state["case_id"], self._store(state), _risk(state))
        return {"findings": [asdict(f) for f in found]}

    def _narrate(self, state: CaseState) -> CaseState:
        feedback = [c for c in _claims(state) if c.status == "rejected"] or None
        claims = self.inv.narrator.draft(_findings(state), self._store(state), _risk(state), feedback)
        return {"claims": [asdict(c) for c in claims]}

    def _verify(self, state: CaseState) -> CaseState:
        claims = _claims(state)
        record = self.inv.verify(state["case_id"], claims, self._store(state), len(state["draft_rounds"]) + 1)
        return {"claims": [asdict(c) for c in claims], "draft_rounds": [*state["draft_rounds"], record]}

    def _package(self, state: CaseState) -> CaseState:
        self._attach(state)
        case = self.inv.package(state["case_id"], state["version"], _risk(state), self._store(state),
                                [GatewayDecision(**d) for d in state["gateway_decisions"]],
                                state["validation"], _findings(state), _claims(state), state["draft_rounds"])
        return {"status": case.status, "generated_at": case.generated_at, "reviews": [], "review_error": ""}

    def _review(self, state: CaseState) -> CaseState:
        # The node runs again from its first line on resume, so nothing may happen before this.
        answer = interrupt({"case_id": state["case_id"], "version": state["version"]})
        self._attach(state)
        case = self.case(state)
        decision = ReviewDecision(**{**answer, "requested_evidence": tuple(answer["requested_evidence"])})
        try:
            granted = self.inv.record_decision(case, decision)
        except PermissionError as exc:            # already in the audit log; the case keeps waiting
            return {"review_error": str(exc)}
        update: CaseState = {"status": case.status, "reviews": case.reviews, "review_error": "",
                             "scope": sorted(self.inv.gateway.scope(case.case_id))}
        if granted is not None:
            update |= {"version": state["version"] + 1, "extra_calls": granted}
        return update

    # -- routing ----------------------------------------------------------------------
    @staticmethod
    def _after_verify(state: CaseState) -> str:
        last = state["draft_rounds"][-1]
        return "narrate" if last["rejected"] and last["round"] < MAX_DRAFT_ROUNDS else "package"

    @staticmethod
    def _after_review(state: CaseState) -> str:
        return {"PENDING_REVIEW": "review", "EVIDENCE_REQUESTED": "collect"}.get(state["status"], END)

    # -- helpers ----------------------------------------------------------------------
    @staticmethod
    def _config(case_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": case_id}}

    def _store(self, state: CaseState) -> EvidenceStore:
        return EvidenceStore.restore(state["case_id"], self.inv.clock,
                                     [EvidenceItem(**i) for i in state["evidence"]])

    def _attach(self, state: CaseState) -> None:
        """After a restart, give the new process the scope and call counter of the case."""
        if state["scope"] and not self.inv.gateway.scope(state["case_id"]):
            self.inv.gateway.restore_case(state["case_id"], state["scope"], self.inv.agent_id)
        self.inv.last_call_no = max(self.inv.last_call_no, state["last_call_no"])
