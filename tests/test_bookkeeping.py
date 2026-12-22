import sqlite3

import pytest

from proofline.contracts import Claim, ReviewDecision
from proofline.verifier import make_fact, verify_claim


@pytest.fixture
def case(inv, risk):
    return inv.run(risk)


def finding(case, code):
    return next(f for f in case.findings if f.code == code)


def test_planted_bookkeeping_errors_exist_in_the_source(db_path):
    c = sqlite3.connect(db_path)
    twice = c.execute("SELECT ref_invoice_id, COUNT(*), COUNT(DISTINCT amount_cents) FROM transactions "
                      "GROUP BY ref_invoice_id HAVING COUNT(*) > 1").fetchall()
    assert len(twice) == 1 and twice[0][1:] == (2, 1)
    over = c.execute("SELECT SUM(n.amount_cents), i.amount_cents FROM credit_notes n "
                     "JOIN invoices i USING (invoice_id) GROUP BY invoice_id").fetchall()
    assert len(over) == 1 and over[0][0] > over[0][1]
    wrong = c.execute("SELECT COUNT(*) FROM journal_entries j JOIN invoices i ON i.invoice_id = j.doc_ref "
                      "WHERE j.revenue_cents <> i.amount_cents").fetchone()[0]
    unbooked = c.execute("SELECT invoice_no FROM invoices WHERE issuer_id = 'E017' AND invoice_id NOT IN "
                         "(SELECT doc_ref FROM journal_entries)").fetchall()
    assert wrong == 1 and unbooked == [("ORC-2026-0900",)]
    assert c.execute("SELECT COUNT(*) FROM journal_entries WHERE receivable_cents <> revenue_cents + tax_cents"
                     ).fetchone()[0] == 0


@pytest.mark.parametrize("code,phrase", [
    ("double_payment", "payments of the same amount"), ("credit_exceeds_invoice", "more than the invoice amount"),
    ("journal_amount_mismatch", "currency units of revenue"), ("invoice_not_booked", "no journal entry")])
def test_each_bookkeeping_error_becomes_a_verified_claim(case, code, phrase):
    assert finding(case, code).status == "confirmed"
    assert any(phrase in c.statement and c.status == "verified" for c in case.claims)


def test_the_ring_invoice_is_the_one_missing_from_the_journal(case):
    missing = finding(case, "invoice_not_booked").data["missing_ids"]
    assert [case.store.get(i).payload["invoice_no"] for i in missing] == ["ORC-2026-0900"]


def test_absence_from_the_journal_needs_journal_evidence(case):
    ids = finding(case, "invoice_not_booked").data["all_ids"]
    for item in case.store.validated("journal_entry"):
        item.validation_status = "rejected"
    with pytest.raises(ValueError, match="needs validated journal_entry evidence"):
        make_fact("x", "count_where", None, ids, "count", case.store, pred="unbooked")


def test_structural_checks_reject_a_claim_the_records_do_not_support(case):
    d = finding(case, "credit_exceeds_invoice").data
    one_note = [d["note_ids"][0], d["invoice_ev"]]
    claim = Claim("C-1", "The credit note is larger than the invoice.", "observation", one_note, [],
                  [{"op": "sum_exceeds", "field": "amount_cents", "evidence_ids": one_note}])
    assert verify_claim(claim, case.store).reasons == ["check_failed:sum_exceeds"]


def test_an_unbalanced_entry_is_rejected_as_evidence(case):
    from proofline.evidence import _numeric_problems
    entry = case.store.validated("journal_entry")[0]
    entry.payload = {**entry.payload, "receivable_cents": 1}
    assert _numeric_problems(entry) == ["entry_unbalanced"]


def test_the_agent_still_cannot_read_the_books_of_an_entity_out_of_scope(inv, risk):
    inv.run(risk)
    call = inv._call(f"CASE-{risk.risk_id}", "probe", "list_journal_entries", {"entity_id": "E021"})
    decision, records = inv.gateway.execute(call)
    assert decision.reason == "out_of_scope:E021" and records is None


def test_bookkeeping_findings_survive_a_second_version(inv, risk):
    first = inv.run(risk)
    second = inv.review(first, ReviewDecision(first.case_id, "request_evidence", "reviewer-01", "more", (), "t"))
    assert {f.code for f in first.findings} == {f.code for f in second.findings}
