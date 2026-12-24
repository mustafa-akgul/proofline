"""One entry per kind of risk event: what to collect, which evidence is required, how to read it.

The gateway, validation, verification, packaging and review are the same for every domain.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from proofline import analysis, signins
from proofline.contracts import Finding, RiskEvent
from proofline.evidence import REQUIRED, SOURCE_SYSTEM, EvidenceStore


@dataclass(frozen=True)
class Domain:
    source_system: str
    plan: Callable[[RiskEvent], list[tuple[str, dict[str, Any]]]]
    required: dict[str, int]
    analyze: Callable[[EvidenceStore, RiskEvent], list[Finding]]
    uncertainty: Callable[[EvidenceStore, RiskEvent, list[Finding]], list[str]]
    timeline: Callable[[EvidenceStore, RiskEvent], list[dict[str, Any]]]
    relations: Callable[[EvidenceStore, RiskEvent], list[dict[str, Any]]]


def _invoice_plan(risk: RiskEvent) -> list[tuple[str, dict[str, Any]]]:
    who = {"entity_id": risk.entity_ref}
    return [("get_entity", {**who}), ("list_invoices", {**who, "role": "any"}), ("list_transactions", {**who}),
            ("monthly_invoice_summary", {**who}), ("list_credit_notes", {**who}), ("list_journal_entries", {**who})]


def _invoice_timeline(store: EvidenceStore, risk: RiskEvent) -> list[dict[str, Any]]:
    month = analysis.window_month(risk)
    return [e for e in analysis.timeline(store) if e["date"].startswith(month)]


DOMAINS = {
    "invoice-flow-anomaly": Domain(
        SOURCE_SYSTEM, _invoice_plan, REQUIRED, analysis.analyze, lambda store, risk, findings: [],
        _invoice_timeline, lambda store, risk: analysis.entity_edges(store, analysis.window_month(risk))),
    signins.CATEGORY: Domain(
        "login-risk-pipeline", signins.plan, signins.REQUIRED, signins.analyze, signins.uncertainty,
        signins.timeline, signins.relations),
}


def domain_for(risk: RiskEvent) -> Domain:
    try:
        return DOMAINS[risk.risk_category]
    except KeyError:
        raise ValueError(f"no investigation is defined for risk category {risk.risk_category!r}") from None
