"""Governed tools. Only read-only tools can ever run; the enforcement tools exist so the
policy has something real to refuse, and they raise if they are ever reached."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Any, Callable

Records = list[dict[str, Any]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    access: str  # read | write | enforcement
    entity_args: tuple[str, ...]
    fn: Callable[[sqlite3.Connection, dict[str, Any], int], Records]
    description: str


def _rows(conn: sqlite3.Connection, sql: str, params: tuple) -> list[dict[str, Any]]:
    cur = conn.execute(sql, params)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _record(kind: str, ref: str, payload: dict, sql: str, params: tuple) -> dict[str, Any]:
    return {"kind": kind, "record_ref": ref, "payload": payload, "sql": sql, "params": list(params)}


def get_entity(conn, args, limit) -> Records:
    sql = "SELECT * FROM entities WHERE entity_id = ?"
    p = (args["entity_id"],)
    return [_record("entity_profile", f"entities:{r['entity_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def list_invoices(conn, args, limit) -> Records:
    role = args.get("role", "any")
    eid = args["entity_id"]
    where = {"issuer": "issuer_id = ?", "recipient": "recipient_id = ?",
             "any": "(issuer_id = ? OR recipient_id = ?)"}[role]
    p = (eid,) if role != "any" else (eid, eid)
    sql = f"SELECT * FROM invoices WHERE {where} ORDER BY issue_date, invoice_id LIMIT {limit + 1}"
    return [_record("invoice", f"invoices:{r['invoice_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def list_transactions(conn, args, limit) -> Records:
    eid = args["entity_id"]
    sql = ("SELECT * FROM transactions WHERE payer_id = ? OR payee_id = ? "
           f"ORDER BY txn_date, txn_id LIMIT {limit + 1}")
    p = (eid, eid)
    return [_record("transaction", f"transactions:{r['txn_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def list_credit_notes(conn, args, limit) -> Records:
    eid = args["entity_id"]
    sql = ("SELECT * FROM credit_notes WHERE issuer_id = ? OR recipient_id = ? "
           f"ORDER BY issue_date, credit_id LIMIT {limit + 1}")
    p = (eid, eid)
    return [_record("credit_note", f"credit_notes:{r['credit_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def list_journal_entries(conn, args, limit) -> Records:
    sql = f"SELECT * FROM journal_entries WHERE entity_id = ? ORDER BY entry_id LIMIT {limit + 1}"
    p = (args["entity_id"],)
    return [_record("journal_entry", f"journal_entries:{r['entry_id']}", r, sql, p) for r in _rows(conn, sql, p)]


MONTHLY_SQL = (
    "SELECT substr(issue_date,1,7) AS month, COUNT(*) AS invoice_count, "
    "SUM(amount_cents) AS total_cents FROM invoices "
    "WHERE issuer_id = ? AND substr(issue_date,1,7) = ? GROUP BY month"
)


def monthly_invoice_summary(conn, args, limit) -> Records:
    eid = args["entity_id"]
    months = [r["m"] for r in _rows(
        conn, "SELECT DISTINCT substr(issue_date,1,7) AS m FROM invoices WHERE issuer_id = ? "
              f"ORDER BY m LIMIT {limit + 1}", (eid,))]
    out: Records = []
    for m in months:
        p = (eid, m)
        for r in _rows(conn, MONTHLY_SQL, p):
            out.append(_record("monthly_summary", f"agg:monthly:{eid}:{m}", r, MONTHLY_SQL, p))
    return out


# -- sign-ins ---------------------------------------------------------------------------------
def get_account(conn, args, limit) -> Records:
    sql = "SELECT * FROM accounts WHERE account_id = ?"
    p = (args["account_id"],)
    return [_record("account_profile", f"accounts:{r['account_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def get_signin(conn, args, limit) -> Records:
    sql = "SELECT * FROM signins WHERE account_id = ? AND login_id = ?"
    p = (args["account_id"], args["login_id"])
    return [_record("signin", f"signins:{r['login_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def list_signins(conn, args, limit) -> Records:
    sql = ("SELECT * FROM signins WHERE account_id = ? AND login_at >= ? AND login_at <= ? "
           f"ORDER BY login_at, login_id LIMIT {limit + 1}")
    p = (args["account_id"], args["since"], args["until"])
    return [_record("signin", f"signins:{r['login_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def _history(kind: str, field: str):
    """Earlier successful sign-ins of an account per country or network, one record each, with a
    query that returns exactly that record so validation can run it again."""
    sql = (f"SELECT {field}, COUNT(*) AS successes, MIN(login_date) AS first_date, MAX(login_date) AS last_date "
           f"FROM signins WHERE account_id = ? AND success = 1 AND login_at < ? AND {field} = ? GROUP BY {field}")

    def fn(conn, args, limit) -> Records:
        account, before = args["account_id"], args["before"]
        values = [r["v"] for r in _rows(
            conn, f"SELECT DISTINCT {field} AS v FROM signins WHERE account_id = ? AND success = 1 AND login_at < ? "
                  f"AND {field} IS NOT NULL ORDER BY v LIMIT {limit + 1}", (account, before))]
        return [_record(kind, f"agg:{kind}:{account}:{before}:{v}", r, sql, (account, before, v))
                for v in values for r in _rows(conn, sql, (account, before, v))]
    return fn


def source_address_day(conn, args, limit) -> Records:
    """Totals of the address behind one sign-in of this account, on the day of that sign-in."""
    sql = ("SELECT d.* FROM ip_days d JOIN signins s ON s.ip = d.ip AND s.login_date = d.login_date "
           "WHERE s.account_id = ? AND s.login_id = ?")
    p = (args["account_id"], args["login_id"])
    return [_record("ip_day", f"ip_days:{r['ip_day_id']}", r, sql, p) for r in _rows(conn, sql, p)]


def _refuse(name: str):
    def fn(conn, args, limit):
        raise PermissionError(f"{name} is an enforcement tool and is never executable by Proofline")
    return fn


REGISTRY: dict[str, ToolSpec] = {
    t.name: t for t in (
        ToolSpec("get_entity", "read", ("entity_id",), get_entity, "Entity profile"),
        ToolSpec("list_invoices", "read", ("entity_id",), list_invoices, "Invoices of an entity"),
        ToolSpec("list_transactions", "read", ("entity_id",), list_transactions, "Payments of an entity"),
        ToolSpec("monthly_invoice_summary", "read", ("entity_id",), monthly_invoice_summary,
                 "Issued invoices per month, one record per month"),
        ToolSpec("list_credit_notes", "read", ("entity_id",), list_credit_notes, "Credit notes of an entity"),
        ToolSpec("list_journal_entries", "read", ("entity_id",), list_journal_entries,
                 "Sales journal entries of an entity"),
        ToolSpec("get_account", "read", ("account_id",), get_account, "Account totals"),
        ToolSpec("get_signin", "read", ("account_id",), get_signin, "One sign-in of an account"),
        ToolSpec("list_signins", "read", ("account_id",), list_signins, "Sign-in attempts of an account in a time range"),
        ToolSpec("signin_country_history", "read", ("account_id",), _history("country_history", "country"),
                 "Earlier successful sign-ins per country"),
        ToolSpec("signin_network_history", "read", ("account_id",), _history("network_history", "asn"),
                 "Earlier successful sign-ins per network"),
        ToolSpec("source_address_day", "read", ("account_id",), source_address_day,
                 "Daily totals of the address behind one sign-in"),
        ToolSpec("flag_entity", "write", ("entity_id",), _refuse("flag_entity"), "Mark an entity"),
        ToolSpec("issue_notice", "enforcement", ("entity_id",), _refuse("issue_notice"), "Send a notice"),
        ToolSpec("freeze_account", "enforcement", ("entity_id",), _refuse("freeze_account"), "Freeze funds"),
    )
}
