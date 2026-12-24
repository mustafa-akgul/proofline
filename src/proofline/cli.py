"""Command line. `python -m proofline demo` runs the whole story end to end."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Iterator

from proofline import signins, synth
from proofline.audit import AuditLog
from proofline.casepkg import build_package, render_html, render_markdown
from proofline.clock import Clock, DeterministicClock
from proofline.contracts import ReviewDecision
from proofline.investigation import PURPOSE, Investigation
from proofline.llm import ModelUnavailable, OllamaModel
from proofline.narrator import LLMNarrator, Narrator, SimulatedFaultyNarrator, TemplateNarrator

USE_COLOR = (sys.stdout.isatty() or "PROOFLINE_COLOR" in os.environ) and "NO_COLOR" not in os.environ


def _c(code: str, text: str) -> str:
    return f"\033[{code}m{text}\033[0m" if USE_COLOR else text


def ok(t: str) -> str: return _c("32", t)
def bad(t: str) -> str: return _c("31", t)
def dim(t: str) -> str: return _c("2", t)
def bold(t: str) -> str: return _c("1", t)
def warn(t: str) -> str: return _c("33", t)


def run_demo(out_dir: Path, live_clock: bool = False, narrator: Narrator | None = None,
             say: Callable[[str], None] = print) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    db, audit_path = out_dir / "synthetic.db", out_dir / "audit.db"
    for p in (db, audit_path):
        p.unlink(missing_ok=True)
    clock: Clock = Clock() if live_clock else DeterministicClock()

    writer = "sentences by a local model" if isinstance(narrator, LLMNarrator) else "no API key"
    say(bold("Proofline demo") + dim(f"  synthetic data, {writer}, scripted human reviewer"))
    counts = synth.generate(str(db))
    say(f"{ok('+')} synthetic data: {counts['entities']} entities, {counts['invoices']} invoices, "
        f"{counts['transactions']} payments, {counts['journal_entries']} journal entries")

    risk = synth.example_risk()
    say(f"{ok('+')} risk event {risk.risk_id}: {risk.entity_ref}, {risk.risk_category} "
        f"{dim('(score ' + str(risk.risk_score) + ', synthetic input)')}")

    audit = AuditLog(str(audit_path), clock)
    inv = Investigation(str(db), audit, clock, narrator or SimulatedFaultyNarrator())

    say("\n" + bold("1  Governed collection") + dim("  every call passes the policy gateway"))
    case1 = inv.run(risk, version=1)
    for d in case1.gateway_decisions:
        c = inv.calls[d.call_id]
        say(f"   {ok('allow') if d.decision == 'allow' else bad('deny ')} {c.tool} {c.args['entity_id']}  {d.reason}")
    probes = [("freeze_account", {"entity_id": risk.entity_ref}), ("list_invoices", {"entity_id": "E021"}),
              ("flag_entity", {"entity_id": risk.entity_ref})]
    probe_results = []
    for tool, args in probes:
        d, _ = inv.gateway.execute(inv._call(case1.case_id, "probe", tool, args))
        probe_results.append((tool, args, d))
        say(f"   {bad('deny ')} {tool} {args['entity_id']}  {d.reason}")

    v = case1.validation
    say("\n" + bold("2  Deterministic validation") + dim("  re-checked against the source, no model"))
    say(f"   {ok('+')} {v['validated']} evidence records validated, {len(v['rejected'])} rejected, "
        f"{len(v['missing'])} requirements missing")
    if v["flagged_text"]:
        say(f"   {warn('!')} {len(v['flagged_text'])} record carries instruction-like text; "
            f"free text is excluded from narrative input")

    say("\n" + bold("3  Narrative and claim-level verification"))
    for rd in case1.draft_rounds:
        say(f"   round {rd['round']}: {rd['drafted']} claims drafted, {len(rd['verified'])} verified, "
            f"{len(rd['rejected'])} rejected")
        for rej in rd["rejected"]:
            say(f"     {bad('x')} {rej['claim_id']} {dim(', '.join(rej['reasons'])[:96])}")
    say(f"   {ok('+')} {len(case1.claims)} verified claims go into the case package")

    pkg1 = build_package(case1, audit)
    say("\n" + bold("4  Case v1 for human review") + dim(f"  ({len(pkg1['uncertainty'])} open questions)"))
    for u in pkg1["uncertainty"][:2]:
        say(f"   {warn('?')} {u}")

    say("\n" + bold("5  Reviewer requests more evidence") + dim("  (scripted reviewer-01)"))
    requests = [{"tool": s["tool"], "entity_id": s["entity_id"], "role": s["role"]}
                for s in case1.suggested_requests if s["tool"] == "list_invoices"]
    d1 = ReviewDecision(case1.case_id, "request_evidence", "reviewer-01",
                        "Need the connecting invoice before judging the chain.",
                        tuple(requests), inv.clock.now())
    case2 = inv.review(case1, d1)
    say(f"   scope now: {', '.join(case2.scope)}  {dim('(each grant needs validated justifying evidence)')}")
    for f in case2.findings:
        say(f"   {ok('+') if f.status == 'confirmed' else warn('?')} {f.status:<9} {f.title}")

    say("\n" + bold("6  Decision boundary"))
    try:
        inv.review(case2, ReviewDecision(case2.case_id, "approve", inv.agent_id, "self-approval", (), ""))
    except PermissionError as exc:
        say(f"   {bad('deny ')} {exc}")
    case2 = inv.review(case2, ReviewDecision(case2.case_id, "approve", "reviewer-01",
                                             "Evidence package accepted for follow-up.", (), inv.clock.now()))
    say(f"   {ok('+')} reviewer-01 approved: decision recorded, no external action triggered")

    pkg2 = build_package(case2, audit)
    valid, first_bad = audit.verify()
    say(f"\n{bold('Audit')}  {audit.count()} records, hash chain "
        f"{ok('valid') if valid else bad('BROKEN at ' + str(first_bad))}")

    (out_dir / "case_v1.json").write_text(json.dumps(pkg1, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "case_v2.json").write_text(json.dumps(pkg2, indent=2, ensure_ascii=False), encoding="utf-8")
    (out_dir / "case_v2.md").write_text(render_markdown(pkg2), encoding="utf-8")
    (out_dir / "case_v2.html").write_text(render_html(pkg2), encoding="utf-8")
    say(f"\nWrote {(out_dir / 'case_v2.md').as_posix()} (+ .html, case_v1.json, case_v2.json, audit.db)")
    return {"case1": case1, "case2": case2, "pkg1": pkg1, "pkg2": pkg2, "audit_valid": valid,
            "probes": probe_results, "inv": inv, "audit": audit, "purpose": PURPOSE}


def cmd_audit_verify(path: str) -> int:
    log = AuditLog(path, Clock())
    valid, first_bad = log.verify()
    print(f"{log.count()} records, chain {'valid' if valid else f'BROKEN at seq {first_bad}'}")
    return 0 if valid else 1


def _narrator(args: argparse.Namespace) -> Narrator:
    return LLMNarrator(OllamaModel(args.model, args.host)) if args.model else TemplateNarrator()


@contextlib.contextmanager
def _open_graph(out_dir: Path, args: argparse.Namespace) -> Iterator[Any]:
    try:
        from langgraph.checkpoint.sqlite import SqliteSaver

        from proofline.graph import GraphInvestigation
    except ImportError:
        raise SystemExit('this command needs LangGraph: pip install -e ".[graph]"') from None
    clock = Clock()
    inv = Investigation(str(out_dir / "synthetic.db"), AuditLog(str(out_dir / "audit.db"), clock), clock,
                        _narrator(args))
    with SqliteSaver.from_conn_string(str(out_dir / "checkpoints.db")) as saver:
        yield GraphInvestigation(inv, saver)


def cmd_case(args: argparse.Namespace) -> int:
    """`case start` runs until the review and exits. `case decide` continues in a new process,
    and `case resume` picks up a case whose process died."""
    out_dir, risk = Path(args.out), synth.example_risk()
    case_id = f"CASE-{risk.risk_id}"
    if args.action == "start":
        out_dir.mkdir(parents=True, exist_ok=True)
        if (out_dir / "checkpoints.db").exists():
            raise SystemExit(f"{out_dir} already holds a case; decide it or choose another --out")
        for name in ("synthetic.db", "audit.db"):
            (out_dir / name).unlink(missing_ok=True)
        synth.generate(str(out_dir / "synthetic.db"))
    elif not (out_dir / "checkpoints.db").exists():
        raise SystemExit(f"no case in {out_dir}; run `proofline case start` first")

    with _open_graph(out_dir, args) as graph:
        if args.action == "start":
            state = graph.start(risk)
        elif args.action == "resume":
            state = graph.resume(case_id)
        else:
            requests = ()
            if args.decision == "request_evidence":
                requests = tuple({k: s[k] for k in ("tool", "entity_id", "role")}
                                 for s in graph.case(graph.state(case_id)).suggested_requests
                                 if s["tool"] == "list_invoices")
            state = graph.decide(ReviewDecision(case_id, args.decision, args.reviewer, args.rationale,
                                                requests, Clock().now()))
        case = graph.case(state)
        pkg = build_package(case, graph.inv.audit)
    (out_dir / f"case_v{case.version}.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False),
                                                         encoding="utf-8")
    (out_dir / f"case_v{case.version}.md").write_text(render_markdown(pkg), encoding="utf-8")
    print(f"{bold(case.case_id)} version {case.version}: {case.status}")
    print(f"{len(case.claims)} verified claims, {len(case.withheld)} withheld, "
          f"{len(case.draft_rounds)} draft round(s), scope {', '.join(case.scope)}")
    for s in case.suggested_requests:
        print(f"{warn('?')} {s['tool']} {s['entity_id']}: {s['reason']}")
    if case.status == "PENDING_REVIEW":
        print(dim(f"Stopped at the review. Continue any time: python -m proofline case decide "
                  f"--out {out_dir.as_posix()} --decision approve|reject|request_evidence"))
    return 0


def cmd_signin(args: argparse.Namespace) -> int:
    """Opens a case for one sign-in risk event, or for every event with --all."""
    data, out_dir = Path(args.data), Path(args.out)
    if not (data / "risk_events.jsonl").is_file() or not (data / "signins.db").is_file():
        raise FileNotFoundError(f"{data.as_posix()} has no risk_events.jsonl and signins.db. "
                                "Run this in the repository folder, or name a folder with --data.")
    events = signins.load_events(data / "risk_events.jsonl")
    if not args.all:
        events = [e for e in events if e.risk_id == args.risk] if args.risk else events[:1]
    if not events:
        raise ValueError(f"no risk event {args.risk or ''} in {data / 'risk_events.jsonl'}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "audit.db").unlink(missing_ok=True)
    clock = Clock()
    audit = AuditLog(str(out_dir / "audit.db"), clock)
    inv = Investigation(str(data / "signins.db"), audit, clock, _narrator(args), agent_id="agent-02")
    reported = confirmed = 0
    for risk in events:
        case = inv.run(risk)
        codes = {signins.UPSTREAM_RULES.get(r.split(":", 1)[0]) for r in risk.detection_evidence}
        reported += len(risk.detection_evidence)
        confirmed += len(codes & {f.code for f in case.findings})
        print(f"{bold(case.case_id)}: {len(case.claims)} verified claims, {len(case.withheld)} withheld, "
              f"{len(case.validation['missing'])} requirements missing")
        for claim in case.claims:
            print(f"   {ok('+')} {claim.statement}")
        pkg = build_package(case, audit)
        (out_dir / f"{case.case_id}.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False), encoding="utf-8")
        (out_dir / f"{case.case_id}.md").write_text(render_markdown(pkg), encoding="utf-8")
        (out_dir / f"{case.case_id}.html").write_text(render_html(pkg), encoding="utf-8")
    valid, _ = audit.verify()
    print(f"\n{len(events)} case(s) in {out_dir.as_posix()}. {confirmed} of {reported} detector reasons confirmed from "
          f"the records. Audit chain {ok('valid') if valid else bad('BROKEN')}. Every case waits for a reviewer.")
    return 0


def cmd_measure(args: argparse.Namespace) -> int:
    from proofline.measure import measure

    result = measure(OllamaModel(args.model, args.host, temperature=args.temperature), args.runs)
    Path(args.out).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "accepted_sentences_to_read"}, indent=2))
    print(f"\nWrote {args.out}. Read `accepted_sentences_to_read`: the verifier checks numbers, ids, dates "
          f"and wording, not the meaning of a sentence.")
    return 0


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    model = argparse.ArgumentParser(add_help=False)
    model.add_argument("--host", default="http://localhost:11434", help="Ollama server")

    ap = argparse.ArgumentParser(prog="proofline", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", parents=[model], help="run the end-to-end demo on synthetic data")
    d.add_argument("--out", default="out", help="output directory (default: out)")
    d.add_argument("--live-clock", action="store_true", help="use wall-clock time instead of the fixed demo clock")
    d.add_argument("--no-faulty-draft", action="store_true", help="skip the simulated faulty first draft")
    d.add_argument("--model", help="let this local Ollama model write the sentences")
    a = sub.add_parser("audit-verify", help="verify the hash chain of an audit database")
    a.add_argument("path")
    c = sub.add_parser("case", parents=[model], help="run the case as a LangGraph graph that waits for the reviewer")
    c.add_argument("action", choices=["start", "decide", "resume"])
    c.add_argument("--out", default="out/case", help="case directory (default: out/case)")
    c.add_argument("--model", help="let this local Ollama model write the sentences")
    c.add_argument("--decision", choices=["approve", "reject", "request_evidence"], default="request_evidence")
    c.add_argument("--reviewer", default="reviewer-01")
    c.add_argument("--rationale", default="Decided on the command line.")
    s = sub.add_parser("signin", parents=[model], help="open a case for a suspicious sign-in from login-risk-pipeline")
    s.add_argument("--data", default="examples/signins", help="folder with risk_events.jsonl and signins.db")
    s.add_argument("--risk", help="risk id (default: the first event)")
    s.add_argument("--all", action="store_true", help="open a case for every event")
    s.add_argument("--out", default="out/signin", help="output directory (default: out/signin)")
    s.add_argument("--model", help="let this local Ollama model write the sentences")
    m = sub.add_parser("measure", parents=[model], help="count how often the verifier rejects a real model")
    m.add_argument("--model", required=True, help="Ollama model name, for example qwen2.5:7b")
    m.add_argument("--runs", type=int, default=5)
    m.add_argument("--temperature", type=float, default=0.7)
    m.add_argument("--out", default="measurement.json")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "demo":
            chosen = _narrator(args) if args.model or args.no_faulty_draft else None
            run_demo(Path(args.out), args.live_clock, chosen)
            return 0
        if args.cmd == "case":
            return cmd_case(args)
        if args.cmd == "signin":
            return cmd_signin(args)
        if args.cmd == "measure":
            return cmd_measure(args)
        return cmd_audit_verify(args.path)
    except (ModelUnavailable, PermissionError, ValueError, FileNotFoundError) as exc:
        print(f"{bad('error')} {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
