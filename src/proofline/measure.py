"""How often does the verifier reject a real model, and why?

Runs the synthetic case (both versions) several times with a model writing the sentences and
counts what the verifier did. The numbers describe one model, one prompt and one synthetic
scenario. They are not an estimate of quality on real data, and they do not count sentences
that the verifier accepted although their meaning is wrong: read a sample of those by hand.
"""

from __future__ import annotations

import statistics
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from proofline import synth
from proofline.audit import AuditLog
from proofline.clock import DeterministicClock
from proofline.contracts import ReviewDecision
from proofline.investigation import Case, Investigation
from proofline.llm import OllamaModel
from proofline.narrator import LLMNarrator


def run_case(db: str, audit_path: str, model: OllamaModel) -> list[Case]:
    clock = DeterministicClock()
    inv = Investigation(db, AuditLog(audit_path, clock), clock, LLMNarrator(model))
    first = inv.run(synth.example_risk())
    requests = tuple({k: s[k] for k in ("tool", "entity_id", "role")}
                     for s in first.suggested_requests if s["tool"] == "list_invoices")
    second = inv.review(first, ReviewDecision(first.case_id, "request_evidence", "reviewer-01",
                                              "scripted request", requests, clock.now()))
    return [first, second]


def summarize(cases: list[Case]) -> dict[str, Any]:
    drafted = rejected = withheld = 0
    reasons: Counter[str] = Counter()
    for case in cases:
        first = case.draft_rounds[0]
        drafted += first["drafted"]
        rejected += len(first["rejected"])
        withheld += len(case.withheld)
        for claim in first["rejected"]:
            reasons.update({r.split(":")[0] for r in claim["reasons"]})
    return {"sentences_first_draft": drafted, "rejected_first_draft": rejected,
            "repaired_within_three_rounds": rejected - withheld, "withheld": withheld,
            "rejection_reasons": dict(reasons.most_common())}


def measure(model: OllamaModel, runs: int, say: Callable[[str], None] = print) -> dict[str, Any]:
    cases: list[Case] = []
    first_seed = model.seed
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db = str(Path(tmp) / "synthetic.db")
        synth.generate(db)
        for n in range(runs):
            model.seed = first_seed + n
            cases += run_case(db, str(Path(tmp) / f"audit-{n}.db"), model)
            say(f"run {n + 1}/{runs}: {summarize(cases[-2:])}")
    return {"model": model.model, "runs": runs, "temperature": model.temperature,
            "seeds": [first_seed, first_seed + runs - 1], **summarize(cases),
            "model_calls": len(model.usage),
            "median_ms_per_call": round(statistics.median(u.ms for u in model.usage)),
            "output_tokens": sum(u.output_tokens for u in model.usage),
            "accepted_sentences_to_read": sorted({c.statement for case in cases for c in case.claims})}
