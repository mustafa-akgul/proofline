"""Suspicious sign-ins, on a small hand-made source with the schema login-risk-pipeline exports."""

import json
import sqlite3

import pytest

from proofline import signins
from proofline.audit import AuditLog
from proofline.casepkg import build_package, render_html, render_markdown
from proofline.cli import main
from proofline.contracts import RiskEvent
from proofline.domains import domain_for
from proofline.investigation import Investigation
from proofline.narrator import LLMNarrator
from proofline.verifier import verify_claim

SCHEMA = """
CREATE TABLE accounts (account_id TEXT PRIMARY KEY, first_seen_on TEXT NOT NULL, last_seen_on TEXT NOT NULL,
    attempts INTEGER NOT NULL, successes INTEGER NOT NULL);
CREATE TABLE signins (login_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, login_at TEXT NOT NULL,
    login_date TEXT NOT NULL, ip TEXT NOT NULL, country TEXT NOT NULL, asn INTEGER, device_type TEXT NOT NULL,
    browser TEXT NOT NULL, os TEXT NOT NULL, success INTEGER NOT NULL);
CREATE TABLE ip_days (ip_day_id TEXT PRIMARY KEY, ip TEXT NOT NULL, login_date TEXT NOT NULL,
    attempts INTEGER NOT NULL, failures INTEGER NOT NULL, accounts_tried INTEGER NOT NULL,
    accounts_opened INTEGER NOT NULL);
"""
ME, OTHER = "ACC-P7", "ACC-N7"
AT = "2020-04-11T17:36:20.715Z"


def signin(n, at, country="NO", asn=100, ok=1, account=ME, ip="81.1.1.1"):
    return (f"LGN-{n}", account, at, at[:10], ip, country, asn, "desktop", "Chrome", "Windows", ok)


# Three quiet days in Norway, five failures, one success from Norway, then the sign-in under review from RS.
ROWS = [signin(1, "2020-04-01T08:00:00.000Z"), signin(2, "2020-04-02T08:00:00.000Z"),
        signin(3, "2020-04-03T08:00:00.000Z"),
        *[signin(10 + i, f"2020-04-11T12:0{i}:00.000Z", ok=0, ip="5.5.5.5") for i in range(5)],
        signin(20, "2020-04-11T17:33:54.793Z"), signin(30, AT, country="RS", asn=999, ip="9.9.9.9"),
        signin(40, "2020-04-20T08:00:00.000Z", country="SE"),
        signin(50, "2020-04-11T10:00:00.000Z", account=OTHER, country="RS", asn=999)]


@pytest.fixture
def make(tmp_path, clock):
    def build(rows=ROWS, ip_day=("IPD-0001", "9.9.9.9", "2020-04-11", 12, 11, 12, 1), narrator=None):
        path = tmp_path / "signins.db"
        path.unlink(missing_ok=True)
        conn = sqlite3.connect(path)
        with conn:
            conn.executescript(SCHEMA)
            conn.execute("INSERT INTO accounts VALUES (?,?,?,?,?)", (ME, "2020-04-01", "2020-04-20", 11, 6))
            conn.executemany("INSERT INTO signins VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
            conn.execute("INSERT INTO ip_days VALUES (?,?,?,?,?,?,?)", ip_day)
        conn.close()
        audit = AuditLog(str(tmp_path / "audit-signin.db"), clock)
        return Investigation(str(path), audit, clock, narrator, agent_id="agent-02"), audit
    return build


def event(*rules, login="LGN-30", at=AT, account=ME) -> RiskEvent:
    return RiskEvent("RISK-30", account, signins.CATEGORY, 1.0, tuple(f"{r}: reported upstream" for r in rules),
                     (f"signins:{login}", "pipeline:test"), at)


ALL = tuple(signins.UPSTREAM_RULES)


def test_every_upstream_reason_is_confirmed_from_the_records(make):
    inv, _ = make()
    case = inv.run(event(*ALL))
    assert [f.code for f in case.findings] == list(signins.UPSTREAM_RULES.values())
    assert [c.statement for c in case.claims] == [
        "Sign-in LGN-30 on 2020-04-11 came from RS. Before it, ACC-P7 had 4 successful sign-ins from 1 country, "
        "none of them from RS.",
        "ACC-P7 signed in from NO (LGN-20) and then from RS (LGN-30) 2 minutes later.",
        "5 failed attempts on ACC-P7 came in the day before sign-in LGN-30, which used a network the account had "
        "not signed in from before.",
        "On 2020-04-11, the source address of sign-in LGN-30 tried 12 accounts, and 11 of its 12 attempts failed."]
    assert case.withheld == [] and case.validation["complete"]
    assert not any("do not confirm" in u for u in domain_for(case.risk).uncertainty(case.store, case.risk, case.findings))


def test_one_minute_is_written_in_the_singular(make):
    inv, _ = make([signin(20, "2020-04-11T17:35:00.000Z") if r[0] == "LGN-20" else r for r in ROWS])
    case = inv.run(event("fast_country_change"))
    assert any(c.statement.endswith("(LGN-30) 1 minute later.") for c in case.claims), [c.statement for c in case.claims]
    assert case.withheld == []


def test_a_later_signin_is_not_part_of_the_history(make):
    inv, _ = make()
    case = inv.run(event(*ALL))
    assert {i.payload["country"] for i in case.store.validated("country_history")} == {"NO"}     # not SE, nine days later


@pytest.mark.parametrize("rows, ip_day, missing", [
    ([*ROWS, signin(4, "2020-04-04T08:00:00.000Z", country="RS")], None, "new_country"),
    ([r for r in ROWS if r[0] not in ("LGN-1", "LGN-2")], None, "new_country"),
    ([r for r in ROWS if r[0] != "LGN-20"], None, "fast_country_change"),
    ([r for r in ROWS if r[0] != "LGN-10"], None, "failed_burst"),
    ([*ROWS, signin(4, "2020-04-04T08:00:00.000Z", asn=999)], None, "failed_burst"),
    (ROWS, ("IPD-0001", "9.9.9.9", "2020-04-11", 20, 11, 12, 9), "password_spray"),
    (ROWS, ("IPD-0001", "9.9.9.9", "2020-04-12", 12, 11, 12, 1), "password_spray")])
def test_an_unsupported_reason_is_listed_as_unconfirmed(make, rows, ip_day, missing):
    inv, audit = make(rows, *([ip_day] if ip_day else []))
    case = inv.run(event(*ALL))
    assert signins.UPSTREAM_RULES[missing] not in [f.code for f in case.findings]
    assert f"The detector reported {missing}, and the collected records do not confirm it" \
        in build_package(case, audit)["uncertainty"]


def test_an_event_that_names_a_failed_or_foreign_signin_yields_no_claim(make):
    inv, audit = make()
    for login in ("LGN-10", "LGN-50", "LGN-999"):
        inv, audit = make()
        case = inv.run(event(*ALL, login=login))
        assert case.claims == [] and case.findings == []
        assert any("was not found as a successful sign-in" in u for u in build_package(case, audit)["uncertainty"])


def test_each_agent_only_reaches_its_own_records(make, db_path, audit, clock):
    signin_inv, _ = make()
    case = signin_inv.run(event(*ALL))

    def reason(inv, tool, args):
        return inv.gateway.execute(inv._call(case.case_id, "probe", tool, args))[0].reason
    assert reason(signin_inv, "get_account", {"account_id": OTHER}) == f"out_of_scope:{OTHER}"
    assert reason(signin_inv, "get_entity", {"entity_id": ME}) == "tool_not_granted_to_role"
    invoice_inv = Investigation(db_path, audit, clock)
    invoice_inv.gateway.open_case(case.case_id, [ME], "agent-01")
    assert reason(invoice_inv, "list_signins", {"account_id": ME}) == "tool_not_granted_to_role"


def claim_of(case, code):
    return next(c for c, f in zip(case.claims, case.findings) if f.code == code)


@pytest.mark.parametrize("old, new, why", [
    ("RS", "RO", "uncited_country:RO"), ("4 successful", "5 successful", "ungrounded_number:5"),
    ("LGN-30", "LGN-31", "uncited_record_id:LGN-31"), ("ACC-P7", "ACC-N7", "uncited_record_id:ACC-N7"),
    ("came from RS", "came from 8.8.8.8 in RS", "uncited_record_id:8.8.8.8"),
    ("2020-04-11", "2020-04-12", "uncited_date:2020-04-12"),
    ("came from", "was a criminal act from", "legal_conclusion:criminal")])
def test_a_changed_sentence_is_rejected(make, old, new, why):
    inv, _ = make()
    case = inv.run(event(*ALL))
    claim = claim_of(case, "signin_from_new_country")
    claim.statement = claim.statement.replace(old, new)
    assert why in verify_claim(claim, case.store).reasons


def test_structural_checks_reject_a_wrong_relation(make):
    inv, _ = make()
    case = inv.run(event(*ALL))
    by_login = {i.payload["login_id"]: i.evidence_id for i in case.store.validated("signin")}
    fast = claim_of(case, "country_changed_quickly")
    fast.facts[0].value = 3.0
    assert any(r.startswith("fact_value_mismatch") for r in verify_claim(fast, case.store).reasons)
    skipping = [by_login["LGN-20"], by_login["LGN-30"]]
    for op, ids, expected in [("consecutive_successes", skipping[::-1], "check_failed:consecutive_successes"),
                              ("within_day_before", skipping, "check_failed:within_day_before")]:
        fast.checks = [{"op": op, "evidence_ids": ids}]
        assert expected in verify_claim(fast, case.store).reasons


def test_tampered_source_record_is_not_used(make):
    inv, _ = make()
    risk = event(*ALL)
    store, _ = inv.collect("CASE-RISK-30", risk, 1, [])
    store.by_ref("signins:LGN-30").payload["country"] = "US"
    report = inv.validate("CASE-RISK-30", store, risk)
    assert report["rejected"] == [store.by_ref("signins:LGN-30").evidence_id]
    assert inv.analyze("CASE-RISK-30", store, risk) == []


def test_model_written_sentence_with_a_swapped_country_goes_back(make):
    class Swaps:
        """Writes RO instead of RS first, and repeats the template once told why it was wrong."""
        def __init__(self):
            self.requests = []

        def complete(self, system, user, schema):
            brief = json.loads(user)
            self.requests.append(brief)
            n = brief["numbers"]
            country = brief["details"]["country"] if "why_it_was_rejected" in brief else "RO"
            return json.dumps({"statement": f"The account had {n['earlier successful sign-ins']} successful sign-ins from "
                                            f"{n['countries before']} country before the one from {country}."})
    model = Swaps()
    rows = [r for r in ROWS if r[0] != "LGN-20" and not r[0].startswith("LGN-1") or r[0] == "LGN-1"]
    inv, _ = make(rows, ("IPD-0001", "9.9.9.9", "2020-04-11", 1, 0, 1, 1), LLMNarrator(model))
    case = inv.run(event("new_country"))
    assert model.requests[1]["why_it_was_rejected"] == ["uncited_country:RO"]
    assert [c.statement for c in case.claims] == [
        "The account had 3 successful sign-ins from 1 country before the one from RS."]


def test_package_shows_signins_not_invoices(make):
    inv, audit = make()
    pkg = build_package(inv.run(event(*ALL)), audit)
    text = render_markdown(pkg)
    assert "| 2020-04-11T17:33:54.793Z | Signed in LGN-20 | NO, AS100, desktop, Chrome |" in text
    assert "## Countries of earlier successful sign-ins" in text and "invoice" not in text.lower()
    assert "Failed attempt LGN-10" in render_html(pkg)
    assert {e["source_system"] for e in pkg["evidence"]} == {"login-risk-pipeline"}


def test_graph_runs_the_same_case(make):
    pytest.importorskip("langgraph")
    from langgraph.checkpoint.memory import InMemorySaver

    from proofline.graph import GraphInvestigation
    plain = make()[0].run(event(*ALL))
    graph = GraphInvestigation(make()[0], InMemorySaver())
    case = graph.case(graph.start(event(*ALL)))
    assert [c.statement for c in case.claims] == [c.statement for c in plain.claims]


def test_unknown_category_is_refused(make):
    inv, _ = make()
    with pytest.raises(ValueError, match="no investigation is defined"):
        inv.run(RiskEvent("RISK-1", ME, "weather", 0.5, (), ("signins:LGN-30",), AT))


GOOD = {"risk_id": "RISK-30", "entity_ref": ME, "risk_category": signins.CATEGORY, "risk_score": 0.5,
        "detection_evidence": ["new_country: x"], "source_refs": ["signins:LGN-30"], "timestamp": AT}


@pytest.mark.parametrize("change", [{"timestamp": "soon"}, {"risk_score": "high"}, {"source_refs": []},
                                    {"risk_category": "invoice-flow-anomaly"}, {"entity_ref": None, "risk_id": None}])
def test_events_off_contract_are_refused(tmp_path, change):
    path = tmp_path / "risk_events.jsonl"
    raw = {k: v for k, v in (GOOD | change).items() if v is not None}
    path.write_text(json.dumps(GOOD) + "\n" + json.dumps(raw) + "\n")
    with pytest.raises(ValueError, match="line 2"):
        signins.load_events(path)


def test_command_opens_cases(make, tmp_path, capsys):
    make()
    (tmp_path / "risk_events.jsonl").write_text(json.dumps(GOOD) + "\n")
    out = tmp_path / "cases"
    assert main(["signin", "--data", str(tmp_path), "--all", "--out", str(out)]) == 0
    assert "1 of 1 detector reasons confirmed" in capsys.readouterr().out
    assert {p.name for p in out.iterdir()} == {"audit.db", "CASE-RISK-30.json", "CASE-RISK-30.md", "CASE-RISK-30.html"}
    assert main(["signin", "--data", str(tmp_path), "--risk", "RISK-404", "--out", str(out)]) == 1
    assert main(["signin", "--data", str(tmp_path / "nowhere"), "--out", str(out)]) == 1
    assert "--data" in capsys.readouterr().err
