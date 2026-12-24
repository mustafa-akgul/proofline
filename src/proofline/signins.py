"""Suspicious sign-ins: what to collect for one, what the records show, and how it is worded.

The risk event comes from an upstream pipeline (login-risk-pipeline) that names one sign-in and
the rules it matched. Nothing in the event is taken as true. Every reason is looked for again in
the collected records, and a reason the records do not support is listed as unconfirmed.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from proofline.contracts import EvidenceItem, Finding, RiskEvent
from proofline.evidence import EvidenceStore
from proofline.verifier import format_value, make_fact

CATEGORY = "suspicious-signin"
REQUIRED = {"account_profile": 1, "signin": 1, "country_history": 1, "ip_day": 1}

MIN_HISTORY = 3              # earlier successful sign-ins before "never seen" means anything
FAST_CHANGE_MINUTES = 360
MIN_FAILURES = 5             # in the 24 hours before the sign-in
SPRAY_ACCOUNTS = 10
SPRAY_FAILURE_SHARE = 0.8

# Rule name used by the upstream pipeline -> finding that confirms it here.
UPSTREAM_RULES = {"new_country": "signin_from_new_country", "fast_country_change": "country_changed_quickly",
                  "failed_burst": "failures_before_signin", "password_spray": "address_tried_many_accounts"}


# -- input ------------------------------------------------------------------------------------
def load_events(path: str | Path) -> list[RiskEvent]:
    """Reads risk events, one JSON object per line, and refuses anything off contract."""
    events = []
    for n, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            event = RiskEvent(risk_id=str(raw["risk_id"]), entity_ref=str(raw["entity_ref"]),
                              risk_category=str(raw["risk_category"]), risk_score=float(raw["risk_score"]),
                              detection_evidence=tuple(str(x) for x in raw["detection_evidence"]),
                              source_refs=tuple(str(x) for x in raw["source_refs"]), timestamp=str(raw["timestamp"]))
            _moment(event.timestamp)
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"line {n} of {path} is not a risk event: {type(exc).__name__}: {exc}") from None
        if event.risk_category != CATEGORY or signin_id(event) is None:
            raise ValueError(f"line {n} of {path}: expected a {CATEGORY} event that names a sign-in")
        events.append(event)
    return events


def signin_id(risk: RiskEvent) -> str | None:
    return next((r.split(":", 1)[1] for r in risk.source_refs if r.startswith("signins:")), None)


def _moment(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


# -- plan -------------------------------------------------------------------------------------
def plan(risk: RiskEvent) -> list[tuple[str, dict[str, Any]]]:
    account, login, at = risk.entity_ref, signin_id(risk) or "", _moment(risk.timestamp)
    return [("get_account", {"account_id": account}),
            ("get_signin", {"account_id": account, "login_id": login}),
            ("list_signins", {"account_id": account, "since": _stamp(at - timedelta(hours=24)),
                              "until": _stamp(at + timedelta(hours=24))}),
            ("signin_country_history", {"account_id": account, "before": _stamp(at)}),
            ("signin_network_history", {"account_id": account, "before": _stamp(at)}),
            ("source_address_day", {"account_id": account, "login_id": login})]


# -- analysis ---------------------------------------------------------------------------------
def trigger(store: EvidenceStore, risk: RiskEvent) -> EvidenceItem | None:
    item = store.by_ref(f"signins:{signin_id(risk)}")
    usable = item is not None and item.validation_status == "validated" and item.payload["success"] == 1
    return item if usable else None


def previous_success(store: EvidenceStore, item: EvidenceItem) -> EvidenceItem | None:
    earlier = [i for i in store.validated("signin")
               if i.payload["success"] == 1 and i.payload["login_at"] < item.payload["login_at"]]
    return max(earlier, key=lambda i: (i.payload["login_at"], i.payload["login_id"]), default=None)


def new_country(store: EvidenceStore, item: EvidenceItem) -> Finding | None:
    history = store.validated("country_history")
    total = sum(h.payload["successes"] for h in history)
    country = item.payload["country"]
    if total < MIN_HISTORY or country in {h.payload["country"] for h in history}:
        return None
    ids = [h.evidence_id for h in history]
    return Finding("F-NEW-COUNTRY", "signin_from_new_country", "Sign-in from a country new to the account",
                   "confirmed", [item.evidence_id, *ids],
                   {"signin_ev": item.evidence_id, "history_ids": ids, "country": country})


def fast_change(store: EvidenceStore, item: EvidenceItem) -> Finding | None:
    prev = previous_success(store, item)
    if prev is None or prev.payload["country"] == item.payload["country"]:
        return None
    gap = _moment(item.payload["login_at"]) - _moment(prev.payload["login_at"])
    if gap >= timedelta(minutes=FAST_CHANGE_MINUTES):
        return None
    ids = [prev.evidence_id, item.evidence_id]
    return Finding("F-FAST-CHANGE", "country_changed_quickly", "Two countries within a few hours", "confirmed", ids,
                   {"pair_ids": ids, "previous_country": prev.payload["country"], "country": item.payload["country"]})


def failures_before(store: EvidenceStore, item: EvidenceItem) -> Finding | None:
    at = _moment(item.payload["login_at"])
    failed = [i for i in store.validated("signin") if i.payload["success"] == 0
              and at - timedelta(hours=24) <= _moment(i.payload["login_at"]) < at]
    networks = store.validated("network_history")
    if len(failed) < MIN_FAILURES or not networks \
            or item.payload["asn"] in {n.payload["asn"] for n in networks}:
        return None
    ids, net = [i.evidence_id for i in failed], [n.evidence_id for n in networks]
    return Finding("F-FAILURES", "failures_before_signin", "Failed attempts before a sign-in from a new network",
                   "confirmed", [item.evidence_id, *ids, *net],
                   {"signin_ev": item.evidence_id, "failed_ids": ids, "network_ids": net})


def many_accounts(store: EvidenceStore, item: EvidenceItem) -> Finding | None:
    for day in store.validated("ip_day"):
        p = day.payload
        if p["ip"] == item.payload["ip"] and p["login_date"] == item.payload["login_date"] \
                and p["accounts_tried"] >= SPRAY_ACCOUNTS and p["failures"] >= SPRAY_FAILURE_SHARE * p["attempts"]:
            return Finding("F-MANY-ACCOUNTS", "address_tried_many_accounts",
                           "Source address tried many accounts that day", "confirmed",
                           [item.evidence_id, day.evidence_id],
                           {"signin_ev": item.evidence_id, "day_ev": day.evidence_id})
    return None


def analyze(store: EvidenceStore, risk: RiskEvent) -> list[Finding]:
    item = trigger(store, risk)
    if item is None:
        return []
    fns = (new_country, fast_change, failures_before, many_accounts)
    return [f for fn in fns if (f := fn(store, item))]


def uncertainty(store: EvidenceStore, risk: RiskEvent, findings: list[Finding]) -> list[str]:
    out = []
    if trigger(store, risk) is None:
        out.append(f"The sign-in named by the risk event ({signin_id(risk)}) was not found as a successful sign-in "
                   "of this account")
    confirmed = {f.code for f in findings}
    for reason in risk.detection_evidence:
        rule = reason.split(":", 1)[0].strip()
        if rule not in UPSTREAM_RULES:
            out.append("The detector gave a reason this investigation has no check for")
        elif UPSTREAM_RULES[rule] not in confirmed:
            out.append(f"The detector reported {rule}, and the collected records do not confirm it")
    out.append("The records show where a sign-in came from, not who made it. Travel, a VPN or a new mobile "
               "network can look the same")
    return out


def timeline(store: EvidenceStore, risk: RiskEvent) -> list[dict[str, str]]:
    """Sign-in attempts of the account in the 24 hours before and after, oldest first."""
    rows = [{"date": i.payload["login_at"], "evidence_id": i.evidence_id,
             "event": f"{'Signed in' if i.payload['success'] else 'Failed attempt'} {i.payload['login_id']}",
             "detail": f"{i.payload['country']}, AS{i.payload['asn']}, {i.payload['device_type']}, {i.payload['browser']}"}
            for i in store.validated("signin")]
    return sorted(rows, key=lambda e: (e["date"], e["evidence_id"]))


def relations(store: EvidenceStore, risk: RiskEvent) -> list[dict[str, Any]]:
    """Countries the account signed in from before this sign-in, most used first."""
    rows = [{k: h.payload[k] for k in ("country", "successes", "first_date", "last_date")}
            for h in store.validated("country_history")]
    return sorted(rows, key=lambda r: (-r["successes"], r["country"]))


# -- wording ----------------------------------------------------------------------------------
Add = Callable[..., None]


def _write_new_country(f: Finding, store: EvidenceStore, risk: RiskEvent, add: Add) -> None:
    s, ids = store.get(f.data["signin_ev"]).payload, f.data["history_ids"]
    facts = [make_fact("earlier successful sign-ins", "sum", "successes", ids, "count", store),
             make_fact("countries before", "count", None, ids, "count", store)]
    n = facts[1].value
    add(f"Sign-in {s['login_id']} on {s['login_date']} came from {s['country']}. Before it, {risk.entity_ref} had "
        f"{format_value('count', facts[0].value)} successful sign-ins from {format_value('count', n)} "
        f"{'country' if n == 1 else 'countries'}, none of them from {s['country']}.", "observation", f.evidence_ids, facts,
        [{"op": "all_pred", "pred": "succeeded", "evidence_ids": [f.data["signin_ev"]]},
         {"op": "value_is_new", "field": "country", "evidence_ids": [f.data["signin_ev"], *ids]}])


def _write_fast_change(f: Finding, store: EvidenceStore, risk: RiskEvent, add: Add) -> None:
    ids = f.data["pair_ids"]
    a, b = (store.get(i).payload for i in ids)
    facts = [make_fact("minutes between", "span_minutes", "login_at", ids, "count", store)]
    unit = "minute" if facts[0].value == 1 else "minutes"
    add(f"{risk.entity_ref} signed in from {a['country']} ({a['login_id']}) and then from {b['country']} "
        f"({b['login_id']}) {format_value('count', facts[0].value)} {unit} later.", "observation", ids, facts,
        [{"op": "all_pred", "pred": "succeeded", "evidence_ids": ids},
         {"op": "not_all_equal", "field": "country", "evidence_ids": ids},
         {"op": "consecutive_successes", "evidence_ids": ids}])


def _write_failures(f: Finding, store: EvidenceStore, risk: RiskEvent, add: Add) -> None:
    s, ids, net = store.get(f.data["signin_ev"]).payload, f.data["failed_ids"], f.data["network_ids"]
    facts = [make_fact("failed attempts", "count", None, ids, "count", store)]
    add(f"{format_value('count', facts[0].value)} failed attempts on {risk.entity_ref} came in the day before "
        f"sign-in {s['login_id']}, which used a network the account had not signed in from before.", "observation",
        f.evidence_ids, facts,
        [{"op": "all_pred", "pred": "failed", "evidence_ids": ids},
         {"op": "all_pred", "pred": "succeeded", "evidence_ids": [f.data["signin_ev"]]},
         {"op": "within_day_before", "evidence_ids": [f.data["signin_ev"], *ids]},
         {"op": "value_is_new", "field": "asn", "evidence_ids": [f.data["signin_ev"], *net]}])


def _write_many_accounts(f: Finding, store: EvidenceStore, risk: RiskEvent, add: Add) -> None:
    s, day = store.get(f.data["signin_ev"]).payload, [f.data["day_ev"]]
    facts = [make_fact("accounts tried", "sum", "accounts_tried", day, "count", store),
             make_fact("failed attempts", "sum", "failures", day, "count", store),
             make_fact("all attempts", "sum", "attempts", day, "count", store)]
    tried, failed, total = (format_value("count", x.value) for x in facts)
    add(f"On {s['login_date']}, the source address of sign-in {s['login_id']} tried {tried} accounts, and {failed} of "
        f"its {total} attempts failed.", "observation", f.evidence_ids, facts,
        [{"op": "all_equal", "field": "ip", "evidence_ids": f.evidence_ids},
         {"op": "all_equal", "field": "login_date", "evidence_ids": f.evidence_ids}])


WRITERS: dict[str, Callable[[Finding, EvidenceStore, RiskEvent, Add], None]] = {
    "signin_from_new_country": _write_new_country, "country_changed_quickly": _write_fast_change,
    "failures_before_signin": _write_failures, "address_tried_many_accounts": _write_many_accounts}
