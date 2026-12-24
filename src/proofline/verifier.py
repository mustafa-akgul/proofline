"""Claim-level verification. Deterministic, no model.

A claim is accepted only if every cited evidence record exists and is validated, every
number in the statement is backed by a fact recomputed from that evidence, every record id
or date mentioned is cited, the structural checks (closed chain, same invoice number, ...)
hold, a hypothesis is worded as one, and the wording stays on the evidence side of the decision boundary: no legal conclusions.
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime, timedelta
from typing import Any

from proofline.analysis import booked_invoice_ids, paid_invoice_ids, tax_mismatch
from proofline.contracts import Claim, EvidenceItem, Fact
from proofline.evidence import EvidenceStore

IP = r"\b\d{1,3}(?:\.\d{1,3}){3}\b"
ID_RE = re.compile(
    IP + r"|\b[A-Z]{2,5}-[A-Za-z0-9-]*\d[A-Za-z0-9-]*\b"   # INV-0007, ORC-2026-0107, EV-0003
    r"|\bE\d{3}\b"                                    # entity ids
    r"|\b\d{4}-\d{2}(?:-\d{2})?\b"                    # dates and months
)
NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
RECORD_ID_RE = re.compile(IP + r"|\b(?:INV|TXN|CRN|JE|LGN|IPD)-\d+\b|\bACC-[NP]\d+\b|\bE\d{3}\b")
COUNTRY_RE = re.compile(r"\b[A-Z]{2}\b")
NOT_A_COUNTRY = {"IP", "OS"}                          # two capitals that sign-in sentences may use
DATE_RE = re.compile(r"(?<![\w-])\d{4}-\d{2}(?:-\d{2})?(?![\w-])")
HEDGE_RE = re.compile(r"\b(cannot|can not|could not|not|un)\s*(be\s+)?confirm\w*", re.IGNORECASE)
LEGAL_RE = re.compile(
    r"\b(fraud\w*|guilt\w*|criminal\w*|illegal\w*|evad\w+|evasion|launder\w*|crime\w*|"
    r"offen[cs]e\w*|violat\w+|committed)\b", re.IGNORECASE)


def format_value(unit: str, value: float) -> str:
    return f"{value / 100:,.2f}" if unit == "money" else f"{value:g}"


def _unsettled(item: EvidenceItem, store: EvidenceStore) -> bool:
    return item.kind == "invoice" and item.payload["invoice_id"] not in paid_invoice_ids(store)


def _unbooked(item: EvidenceItem, store: EvidenceStore) -> bool:
    return item.kind == "invoice" and item.payload["invoice_id"] not in booked_invoice_ids(store)


PREDICATES = {
    "succeeded": lambda item, store: item.kind == "signin" and item.payload["success"] == 1,
    "failed": lambda item, store: item.kind == "signin" and item.payload["success"] == 0,
    "tax_mismatch": lambda item, store: tax_mismatch(item),
    "unsettled": _unsettled,
    "unbooked": _unbooked,
}
# An absence can only be claimed when the records it is judged against were collected.
PREDICATE_NEEDS = {"unsettled": "transaction", "unbooked": "journal_entry"}


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def compute_fact(fact: Fact, store: EvidenceStore) -> float:
    items = []
    for eid in fact.evidence_ids:
        item = store.get(eid)
        if item is None or item.validation_status != "validated":
            raise ValueError(f"evidence {eid} missing or not validated")
        items.append(item)
    if fact.agg == "count":
        return float(len(items))
    if fact.agg == "count_where":
        pred = PREDICATES[fact.pred or ""]
        need = PREDICATE_NEEDS.get(fact.pred or "")
        if need and not store.validated(need):
            raise ValueError(f"predicate '{fact.pred}' needs validated {need} evidence")
        return float(sum(1 for i in items if pred(i, store)))
    if fact.agg == "span_minutes":                    # whole minutes between the first and the last record
        times = [_moment(i.payload[fact.field]) for i in items]
        return float((max(times) - min(times)).total_seconds() // 60)
    values = [i.payload[fact.field] for i in items]
    return float({"sum": sum, "max": max, "min": min, "median": statistics.median}[fact.agg](values))


def make_fact(label: str, agg: str, field: str | None, ids: list[str], unit: str,
              store: EvidenceStore, pred: str | None = None) -> Fact:
    f = Fact(label, agg, field, list(ids), 0.0, unit, pred)
    f.value = compute_fact(f, store)
    return f


def _check(check: dict[str, Any], store: EvidenceStore) -> str | None:
    items = [store.get(i) for i in check["evidence_ids"]]
    if any(i is None or i.validation_status != "validated" for i in items):
        return f"check_{check['op']}:evidence_unavailable"
    ps = [i.payload for i in items if i]
    op = check["op"]
    if op == "all_equal":
        ok = len({p[check["field"]] for p in ps}) == 1
    elif op == "not_all_equal":
        ok = len({p[check["field"]] for p in ps}) > 1
    elif op == "closed_chain":
        ok = all(ps[k]["recipient_id"] == ps[k + 1]["issuer_id"] for k in range(len(ps) - 1)) \
            and ps[-1]["recipient_id"] == ps[0]["issuer_id"]
    elif op == "same_month":
        ok = len({p[check["field"]][:7] for p in ps}) == 1
    elif op == "within_ratio":
        vals = [p[check["field"]] for p in ps]
        ok = max(vals) / min(vals) <= 1 + check["ratio"]
    elif op == "sum_exceeds":     # last record is the reference
        ok = sum(p[check["field"]] for p in ps[:-1]) > ps[-1][check["field"]]
    elif op == "differs":         # one field of the first record against one of the second
        ok = ps[0][check["fields"][0]] != ps[1][check["fields"][1]]
    elif op == "value_is_new":    # the first record holds a value that none of the others holds
        ok = len(ps) > 1 and ps[0][check["field"]] not in {p[check["field"]] for p in ps[1:]}
    elif op == "within_day_before":   # every other record is at most 24 hours older than the first
        at = _moment(ps[0]["login_at"])
        ok = all(at - timedelta(hours=24) <= _moment(p["login_at"]) < at for p in ps[1:])
    elif op == "consecutive_successes":   # no other collected success lies between the two
        first, last = ps[0]["login_at"], ps[-1]["login_at"]
        ok = first < last and not any(first < i.payload["login_at"] < last and i.payload["success"] == 1
                                      for i in store.validated("signin"))
    elif op == "all_pred":
        ok = all(PREDICATES[check["pred"]](i, store) for i in items if i)
    else:
        return f"check_unknown:{op}"
    return None if ok else f"check_failed:{op}"


def verify_claim(claim: Claim, store: EvidenceStore) -> Claim:
    reasons: list[str] = []
    stripped = ID_RE.sub(" ", claim.statement)

    if not claim.evidence_ids:
        reasons.append("no_evidence_cited")
    cited: list[EvidenceItem] = []
    for eid in claim.evidence_ids:
        item = store.get(eid)
        if item is None:
            reasons.append(f"unknown_evidence:{eid}")
        elif item.validation_status != "validated":
            reasons.append(f"evidence_not_validated:{eid}")
        else:
            cited.append(item)

    for word in sorted({m.group(0).lower() for m in LEGAL_RE.finditer(claim.statement)}):
        reasons.append(f"legal_conclusion:{word}")

    # Every number in the text must be one of the stated facts, and each fact must be right.
    shown = set()
    for fact in claim.facts:
        if not set(fact.evidence_ids) <= set(claim.evidence_ids):
            reasons.append(f"fact_uses_uncited_evidence:{fact.label}")
            continue
        try:
            actual = compute_fact(fact, store)
        except (ValueError, KeyError) as exc:
            reasons.append(f"fact_not_computable:{fact.label}:{exc}")
            continue
        if abs(actual - fact.value) > 1e-9:
            reasons.append(f"fact_value_mismatch:{fact.label}:claimed {format_value(fact.unit, fact.value)}"
                           f" actual {format_value(fact.unit, actual)}")
        shown.add(format_value(fact.unit, fact.value).replace(",", ""))
    for token in NUM_RE.findall(stripped):
        if token.replace(",", "").rstrip(".") not in shown:
            reasons.append(f"ungrounded_number:{token}")
    for fact in claim.facts:
        if format_value(fact.unit, fact.value).replace(",", "") not in stripped.replace(",", ""):
            reasons.append(f"fact_not_stated:{fact.label}")

    # Record ids in the text must belong to the cited evidence.
    known: set[str] = set()
    for i in cited:
        known |= {str(v) for v in i.payload.values()}
        known |= set(i.record_ref.split(":"))
        known |= {str(p) for p in i.provenance.get("params", [])}
    for rid in set(RECORD_ID_RE.findall(claim.statement)):
        if rid not in known:
            reasons.append(f"uncited_record_id:{rid}")
    # A swapped country code would turn the sentence around, so codes must be cited as well.
    if any(i.kind in ("signin", "country_history") for i in cited):
        for code in set(COUNTRY_RE.findall(stripped)) - NOT_A_COUNTRY:
            if code not in known:
                reasons.append(f"uncited_country:{code}")
    # Dates are not numbers to recompute, but they must still occur in the cited records.
    dates = {v for v in known if DATE_RE.fullmatch(v)}
    for day in set(DATE_RE.findall(claim.statement)):
        if day not in dates and not any(d.startswith(f"{day}-") for d in dates):
            reasons.append(f"uncited_date:{day}")

    if claim.kind == "hypothesis" and not HEDGE_RE.search(claim.statement):
        reasons.append("hypothesis_stated_as_fact")

    for check in claim.checks:
        if problem := _check(check, store):
            reasons.append(problem)

    claim.reasons = sorted(set(reasons))
    claim.status = "rejected" if claim.reasons else "verified"
    return claim


def verify_claims(claims: list[Claim], store: EvidenceStore) -> list[Claim]:
    return [verify_claim(c, store) for c in claims]
