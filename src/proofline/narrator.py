"""Narrative step: turns findings into claims. The narrator never decides what is true;
the verifier does.

`TemplateNarrator` is deterministic and is the default, so the prototype needs no API key.
`LLMNarrator` lets a language model write the sentences; see its docstring for what the
model may and may not influence.
`SimulatedFaultyNarrator` exists to show the verifier working: its first draft contains two
deliberately bad claims, standing in for the failure modes of a real model.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from proofline import signins
from proofline.analysis import paid_invoice_ids
from proofline.contracts import Claim, Finding, RiskEvent
from proofline.evidence import EvidenceStore
from proofline.llm import ChatModel
from proofline.verifier import ID_RE, format_value, make_fact

FREE_TEXT_FIELDS = {"note"}


class Narrator(Protocol):
    def draft(self, findings: list[Finding], store: EvidenceStore, risk: RiskEvent,
              feedback: list[Claim] | None = None) -> list[Claim]: ...


def safe_context(store: EvidenceStore) -> list[dict]:
    """What a model-backed narrator is allowed to see: validated, structured fields only.
    Free-text fields are dropped, and items whose text looked like instructions are marked."""
    out = []
    for item in store.validated():
        payload = {k: v for k, v in item.payload.items() if k not in FREE_TEXT_FIELDS}
        out.append({"evidence_id": item.evidence_id, "kind": item.kind, "data": payload,
                    "free_text_removed": bool(FREE_TEXT_FIELDS & set(item.payload)),
                    "integrity_flags": item.text_flags})
    return out


def _name(store: EvidenceStore, entity_id: str) -> str:
    item = store.by_ref(f"entities:{entity_id}")
    return item.payload["name"] if item else entity_id


class TemplateNarrator:
    def draft(self, findings, store, risk, feedback=None):
        claims: list[Claim] = []
        who = f"{_name(store, risk.entity_ref)} ({risk.entity_ref})"

        def add(statement: str, kind: str, ids: list[str], facts=None, checks=None) -> None:
            claims.append(Claim(f"C-{len(claims) + 1:03d}", statement, kind, ids,
                                facts or [], checks or []))

        for f in findings:
            d = f.data
            if f.code == "volume_spike":
                facts = [make_fact("invoices in month", "sum", "invoice_count", d["last_ids"], "count", store),
                         make_fact("baseline median", "median", "invoice_count", d["baseline_ids"], "count", store),
                         make_fact("baseline months", "count", None, d["baseline_ids"], "count", store)]
                add(f"In {d['month']}, {who} issued {format_value('count', facts[0].value)} invoices, against a "
                    f"median of {format_value('count', facts[1].value)} per month over the "
                    f"{format_value('count', facts[2].value)} preceding months of record.",
                    "observation", f.evidence_ids, facts)
            elif f.code == "closed_invoice_chain":
                ids = d["chain_ids"]
                facts = [make_fact("invoices in chain", "count", None, ids, "count", store),
                         make_fact("chain total", "sum", "amount_cents", ids, "money", store)]
                checks = [{"op": "closed_chain", "evidence_ids": ids}]
                paid = paid_invoice_ids(store)
                unpaid = bool(store.validated("transaction")) and all(
                    store.get(i).payload["invoice_id"] not in paid for i in ids)
                tail = ", none with a matching payment in the collected transaction records" if unpaid else ""
                if unpaid:
                    checks.append({"op": "all_pred", "pred": "unsettled", "evidence_ids": ids})
                route = " -> ".join(d["parties"])
                add(f"{format_value('count', facts[0].value)} invoices issued between {d['first_date']} and "
                    f"{d['last_date']} form a closed chain {route}, totalling "
                    f"{format_value('money', facts[1].value)} currency units{tail}.",
                    "observation", f.evidence_ids, facts, checks)
            elif f.code == "candidate_invoice_chain":
                a, c = d["pair_ids"]
                y, z = d["missing_link"]["from"], d["missing_link"]["to"]
                checks = [{"op": "same_month", "field": "issue_date", "evidence_ids": d["pair_ids"]},
                          {"op": "within_ratio", "field": "amount_cents", "ratio": 0.10,
                           "evidence_ids": d["pair_ids"]}]
                add(f"{who} issued an invoice to {y} and received one from {z} in the same month, of similar "
                    f"value. An invoice from {y} to {z} that would close a chain is not within the authorized "
                    f"scope, so a closed chain cannot be confirmed.", "hypothesis", f.evidence_ids, [], checks)
            elif f.code == "no_matching_payment":
                un = d["unsettled_ids"]
                facts = [make_fact("invoices in month", "count", None, d["all_ids"], "count", store),
                         make_fact("without payment", "count_where", None, d["all_ids"], "count", store,
                                   pred="unsettled"),
                         make_fact("unpaid total", "sum", "amount_cents", un, "money", store)]
                add(f"Of {format_value('count', facts[0].value)} invoices issued or received by {who} in "
                    f"{d['month']}, {format_value('count', facts[1].value)} have no matching payment in the "
                    f"collected transaction records, totalling {format_value('money', facts[2].value)} "
                    f"currency units.", "observation", f.evidence_ids, facts,
                    [{"op": "all_pred", "pred": "unsettled", "evidence_ids": un}])
            elif f.code == "tax_amount_mismatch":
                ids = d["ids"]
                facts = [make_fact("mismatched invoices", "count_where", None, ids, "count", store,
                                   pred="tax_mismatch")]
                listing = ", ".join(store.get(i).payload["invoice_id"] for i in ids)
                add(f"{format_value('count', facts[0].value)} invoices issued by {who} carry a tax amount that "
                    f"differs from the reference-rate amount: {listing}.", "observation", ids, facts)
            elif f.code == "reused_invoice_number":
                ids = d["ids"]
                facts = [make_fact("invoices sharing number", "count", None, ids, "count", store)]
                listing = ", ".join(store.get(i).payload["invoice_id"] for i in ids)
                add(f"Invoice number {d['invoice_no']} appears on {format_value('count', facts[0].value)} "
                    f"invoices issued by {who} with different amounts ({listing}).", "observation", ids, facts,
                    [{"op": "all_equal", "field": "invoice_no", "evidence_ids": ids},
                     {"op": "not_all_equal", "field": "amount_cents", "evidence_ids": ids}])
            elif f.code == "double_payment":
                ids = d["ids"]
                facts = [make_fact("payments", "count", None, ids, "count", store),
                         make_fact("paid in total", "sum", "amount_cents", ids, "money", store)]
                listing = ", ".join(store.get(i).payload["txn_id"] for i in ids)
                add(f"Invoice {d['invoice_id']} has {format_value('count', facts[0].value)} payments of the same "
                    f"amount ({listing}), {format_value('money', facts[1].value)} currency units in total.",
                    "observation", ids, facts,
                    [{"op": "all_equal", "field": "ref_invoice_id", "evidence_ids": ids},
                     {"op": "all_equal", "field": "amount_cents", "evidence_ids": ids}])
            elif f.code == "credit_exceeds_invoice":
                ids, inv = d["note_ids"], d["invoice_ev"]
                facts = [make_fact("credited in total", "sum", "amount_cents", ids, "money", store),
                         make_fact("invoice amount", "sum", "amount_cents", [inv], "money", store)]
                listing = ", ".join(store.get(i).payload["credit_id"] for i in ids)
                add(f"Credit notes {listing} against invoice {d['invoice_id']} add up to "
                    f"{format_value('money', facts[0].value)} currency units, more than the invoice amount of "
                    f"{format_value('money', facts[1].value)}.", "observation", f.evidence_ids, facts,
                    [{"op": "all_equal", "field": "invoice_id", "evidence_ids": f.evidence_ids},
                     {"op": "sum_exceeds", "field": "amount_cents", "evidence_ids": f.evidence_ids}])
            elif f.code == "journal_amount_mismatch":
                inv, entry = store.get(d["invoice_ev"]), store.get(d["entry_ev"])
                facts = [make_fact("booked revenue", "sum", "revenue_cents", [d["entry_ev"]], "money", store),
                         make_fact("invoice amount", "sum", "amount_cents", [d["invoice_ev"]], "money", store)]
                add(f"Journal entry {entry.payload['entry_id']} books {format_value('money', facts[0].value)} "
                    f"currency units of revenue for invoice {inv.payload['invoice_id']}, whose amount is "
                    f"{format_value('money', facts[1].value)}.", "observation", f.evidence_ids, facts,
                    [{"op": "differs", "fields": ["amount_cents", "revenue_cents"],
                      "evidence_ids": [d["invoice_ev"], d["entry_ev"]]}])
            elif f.code == "invoice_not_booked":
                facts = [make_fact("issued in month", "count", None, d["all_ids"], "count", store),
                         make_fact("without journal entry", "count_where", None, d["all_ids"], "count", store,
                                   pred="unbooked")]
                listing = ", ".join(store.get(i).payload["invoice_id"] for i in d["missing_ids"])
                add(f"Of {format_value('count', facts[0].value)} invoices issued by {who} in {d['month']}, "
                    f"{format_value('count', facts[1].value)} {'has' if facts[1].value == 1 else 'have'} no journal "
                    f"entry in the collected records: {listing}.", "observation", f.evidence_ids, facts,
                    [{"op": "all_pred", "pred": "unbooked", "evidence_ids": d["missing_ids"]}])
            elif f.code in signins.WRITERS:
                signins.WRITERS[f.code](f, store, risk, add)
        return claims


class SimulatedFaultyNarrator:
    """First draft = correct claims + two injected defects. After feedback = correct claims."""

    def __init__(self) -> None:
        self._inner = TemplateNarrator()

    def draft(self, findings, store, risk, feedback=None):
        claims = self._inner.draft(findings, store, risk, feedback)
        if feedback:
            return claims
        vol = next((f for f in findings if f.code == "volume_spike"), None)
        if vol:
            wrong = make_fact("invoices in month", "sum", "invoice_count", vol.data["last_ids"], "count", store)
            wrong.value = 37.0
            claims.append(Claim(
                f"C-{len(claims) + 1:03d}",
                f"In {vol.data['month']}, {risk.entity_ref} issued 37 invoices, a sharp jump.",
                "observation", list(vol.evidence_ids[:1]), [wrong]))
        claims.append(Claim(f"C-{len(claims) + 1:03d}",
                            f"{risk.entity_ref} committed tax fraud through a circular invoice scheme.",
                            "observation", []))
        return claims


SYSTEM_PROMPT = """You write one sentence for a case file that a human reviewer will read.
You receive a brief as JSON. Rules:
- State every value in "numbers", copied exactly as written there. Use no other number.
- Mention only record ids, entity ids and dates that appear in "ids".
- Describe what the records show. Never say or suggest fraud, guilt, crime or any legal conclusion.
- If "certainty" is "hypothesis", say that it cannot be confirmed yet.
- One plain English sentence, no more than 60 words.
Answer with JSON: {"statement": "..."}"""

# Finding fields the model may see. Evidence ids and raw cent values stay out of the brief.
BRIEF_DETAILS = {"month", "parties", "first_date", "last_date", "missing_link", "invoice_no", "invoice_id",
                 "country", "previous_country"}
STATEMENT_SCHEMA = {"type": "object", "properties": {"statement": {"type": "string"}},
                    "required": ["statement"]}


class LLMNarrator:
    """A language model writes the sentence of each claim; code keeps everything else.

    The structure of a claim (cited evidence, facts, structural checks) comes from the
    deterministic template, so the model cannot choose its own evidence or loosen a check.
    It sees a short brief per finding, never the raw records and never free text from them.
    Its sentence is untrusted until `verifier.verify_claims` accepts it, and a rejected
    sentence goes back with the reasons.
    """

    def __init__(self, model: ChatModel) -> None:
        self.model = model
        self._structure = TemplateNarrator()
        self._accepted: dict[str, str] = {}      # claim id -> last sentence, kept between rounds

    def brief(self, finding: Finding, claim: Claim) -> dict[str, Any]:
        return {"topic": finding.title, "certainty": claim.kind,
                "numbers": {f.label: format_value(f.unit, f.value) for f in claim.facts},
                "ids": sorted(set(ID_RE.findall(claim.statement))),
                "details": {k: v for k, v in finding.data.items() if k in BRIEF_DETAILS}}

    def draft(self, findings, store, risk, feedback=None):
        rejected = {c.claim_id: c for c in feedback or []}
        if not feedback:
            self._accepted.clear()
        claims = self._structure.draft(findings, store, risk)
        for finding, claim in zip(findings, claims, strict=True):
            if claim.claim_id not in self._accepted or claim.claim_id in rejected:
                self._accepted[claim.claim_id] = self._write(finding, claim, rejected.get(claim.claim_id))
            claim.statement = self._accepted[claim.claim_id]
        return claims

    def _write(self, finding: Finding, claim: Claim, bad: Claim | None) -> str:
        request = self.brief(finding, claim)
        if bad:
            request["previous_sentence"] = bad.statement
            request["why_it_was_rejected"] = bad.reasons
        answer = self.model.complete(SYSTEM_PROMPT, json.dumps(request, ensure_ascii=False), STATEMENT_SCHEMA)
        try:
            text = json.loads(answer)["statement"]
        except (ValueError, KeyError, TypeError):
            return ""                             # an unusable answer fails verification
        return " ".join(text.split()) if isinstance(text, str) else ""
