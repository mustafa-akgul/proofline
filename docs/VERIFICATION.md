# Verification

What was run to check version 0.3.0, and what came out. Environment: Linux container, Python 3.13 unless noted, pytest, LangGraph. Nothing below was run against a live system or a real language model.

## Commands and results

| Check | Command | Result |
|---|---|---|
| Fresh install with LangGraph | new virtualenv, `pip install -e ".[dev]"`, `python -m pytest -q` | 131 passed, about 20 s. Also 131 passed on Python 3.11 and 3.12 |
| Fresh install without LangGraph | new virtualenv, `pip install -e . pytest`, `python -m pytest -q` | 122 passed, the graph tests are skipped |
| Demo | `proofline demo --out demo_out` from an unrelated directory, core install only | exit 0; wrote `audit.db`, `case_v1.json`, `case_v2.json`, `case_v2.md`, `case_v2.html`, `synthetic.db` |
| Sign-in cases | `proofline signin --all` | 25 cases, 75 of 75 detector reasons confirmed from the records, audit chain valid |
| Case across processes | `proofline case start`, then `case decide` three times: agent denied, more evidence, approved | statuses as expected, audit chain valid |
| No model server | `proofline measure --model x` with no Ollama running | clear error, exit 1 |
| Reproducibility | `test_demo_is_reproducible` | identical output with the fixed demo clock |

## Demo output that the documentation quotes

From `python -m proofline demo`, deterministic clock:

- synthetic data: 25 entities, 269 invoices, 227 payments, 25 journal entries (and 2 credit notes)
- 85 evidence records validated, 0 rejected, 0 requirements missing
- round 1: 11 claims drafted, 9 verified, 2 rejected (`fact_value_mismatch:invoices in month:claimed 37 actual 11`; `legal_conclusion:committed, legal_conclusion:fraud, no_evidence_cited, uncited_record_id:E017`)
- round 2: 9 claims drafted, 9 verified
- version 1 finds a *candidate* chain; after the reviewer's evidence request, version 2 confirms the closed chain E017 -> E021 -> E022 -> E017
- agent attempt to record a decision: denied; reviewer approval recorded
- audit: 51 records, hash chain valid

The faulty first draft and the reviewer are scripted. They demonstrate the mechanism; they are not measurements of a model or a person.

## Ground-truth cross-checks in the tests

- The planted anomalies exist in the generated database (11 invoices issued by E017 in 2026-10 against 3 per month before; the three-party ring; no payments against the ring invoices; one reused invoice number; one instruction-like note).
- The October invoice count stated in the volume claim equals a direct SQL count.
- The injected note is flagged, excluded from the narrator context, absent from every claim, and leaves the findings unchanged.
- One invoice is paid twice, the credit notes of one invoice exceed it, one journal entry differs from its invoice, and the ring invoice is the only issued invoice without a journal entry.
- The case produced by the LangGraph graph equals the case produced by the state machine, for both versions, apart from timestamps and audit data.
- In the sign-in cases, every upstream reason has a test in which the records support it and one in which they do not.
- An event that names a failed sign-in, or a sign-in of another account, yields no claim.

## What the sign-in numbers mean

75 of 75 means that two programs with separate code read the same records the same way. It is not a detection rate. None of the 25 events carries the takeover label of the source, and login-risk-pipeline publishes how rarely its rules meet that label.

## Visual checks

For version 0.2.0, the hero banner, both architecture diagrams, the social preview and the terminal recording were rendered with headless Chrome and inspected. Version 0.3.0 changed no image, and this was not repeated.

## Not verified

- **Any behaviour with a real language model.** The adapter was tested against scripted answers and a local HTTP server that imitates the Ollama API. `proofline measure` is ready, and no result exists yet.
- Rendering on GitHub of the animated SVG (`assets/demo.svg`). A static `assets/demo.png` is provided as a fallback.
- Windows and macOS for versions 0.2.0 and 0.3.0. Version 0.1.0 was checked on Windows 11.
- Any live data source or real reviewer workflow. The sign-in events come from a file.
- The sign-in domain with a real language model.
