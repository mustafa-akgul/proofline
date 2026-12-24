<p align="center">
  <img src="assets/hero.svg" alt="Proofline: evidence-grounded investigation agent" width="100%">
</p>

# Proofline

**An investigation agent that cannot assert what it cannot prove.** A risk event goes in. Every statement in the case file that comes out is tied to a source record, re-checked by code, and reviewed by a human who makes the decision.

<p align="center">
  <a href="https://github.com/mustafa-akgul/proofline/actions/workflows/ci.yml"><img src="https://github.com/mustafa-akgul/proofline/actions/workflows/ci.yml/badge.svg" alt="tests"></a>
</p>

Proofline is a reference prototype of that idea. It covers two kinds of risk event: anomalies in synthetic invoice and payment data, and suspicious sign-ins from a public data set. The core runs offline with the Python standard library and needs no API key. A local language model and LangGraph are optional. 131 tests cover it.

```bash
git clone https://github.com/mustafa-akgul/proofline.git && cd proofline
pip install -e ".[dev]"
python -m proofline demo        # well under a second, writes out/case_v2.md
python -m proofline signin      # one case from a public sign-in data set
python -m pytest                # 131 tests
```

## The 10-second version

- **Every tool call goes through one gate.** Read-only by policy and by the database handle, scoped to the entities in the case, audited in a hash-chained log.
- **A model may draft, never decide what is true.** Claims are checked by deterministic code: numbers recomputed from evidence, ids cited, no legal conclusions. Rejected claims go back; claims that keep failing are withheld.
- **A human decides.** Approve, reject, or ask for more evidence. The agent cannot approve its own case, and an approval triggers no external action.

<p align="center">
  <img src="assets/demo.png" alt="Output of python -m proofline demo" width="100%">
</p>

<p align="center"><sub>Real output of <code>python -m proofline demo</code>. The reviewer is scripted and the first narrative draft is deliberately faulty, to show the checks working. <a href="assets/demo.svg">Animated version</a>.</sub></p>

## What it is, and what it is not

| It is | It is not |
|---|---|
| A worked design for an evidence-to-case workflow, with the safety-critical core implemented and tested | A product, a deployed system, or something with measured accuracy |
| A demonstration that claim verification, policy enforcement and audit can be plain, testable code | Evidence of how well any model writes. The default narrator is a deterministic template, and **no real-model result is published yet** (see [measuring a model](#measuring-a-real-model)) |
| Runnable end to end in well under a second | Connected to a live data source or a case-management system |
| Explicit about what is designed but not built (see [status](#status)) | A detector. Detection is upstream; Proofline starts from a risk event. For sign-ins the upstream is [login-risk-pipeline](https://github.com/mustafa-akgul/login-risk-pipeline) |

The invoice-ring scenario is fictional. All entities, amounts and the "risk score" are generated.

## How it works

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/overview-dark.png">
    <img src="assets/overview.png" alt="Proofline overview: plan and collect, validate, narrate, verify claims, human review" width="100%">
  </picture>
</p>

The [one-page executive architecture](assets/architecture-executive.png) shows every component and what is built versus design only.

1. **Plan and collect.** The controller asks for evidence through the gateway. Each record becomes an evidence item with its tool, query, parameters and call id.
2. **Validate.** Code re-reads each record from the source through a separate read-only handle, checks numeric sanity, and reports what is missing. Only validated items continue.
3. **Analyze.** Rule-based findings from validated evidence: volume against the entity's own baseline, closed invoice chains, tax amounts, reused invoice numbers, invoices without a matching payment, double payments, credit notes above the invoice they correct, and invoices that the journal misstates or misses. A finding is *confirmed* or only a *candidate*.
4. **Narrate and verify.** Findings become claims. The verifier accepts a claim only if its evidence exists and is validated, every number matches a value recomputed from that evidence, every record id in the text is cited, its structural checks hold, and it contains no legal conclusion.
5. **Review.** The case package lists verified claims, an evidence matrix, a timeline, the entity graph, and what could not be established. The reviewer can ask for more evidence; the request re-enters at step 1, and the scope grows only when a validated record actually names the new entity.

In the demo, version 1 of the case can only say a closed invoice chain is *possible*, because the connecting invoice is outside the authorized scope. The reviewer's request widens the scope under policy, and version 2 confirms the chain.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/claim-verification-loop-dark.png">
    <img src="assets/claim-verification-loop.png" alt="Claim verification loop" width="100%">
  </picture>
</p>

The [engineering architecture](assets/architecture-engineering.png) shows the trust zones, modules and data contracts. [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) covers them in prose, including the threat model for instructions hidden in evidence text.

## Sample output

[`examples/case_v2.md`](examples/case_v2.md) is the case package the demo produces. The summary section reads:

> **C-002** (observation): 3 invoices issued between 2026-10-06 and 2026-10-21 form a closed chain E017 -> E021 -> E022 -> E017, totalling 1,425,000.00 currency units, none with a matching payment in the collected transaction records.

Every number in that sentence is recomputed from the three cited invoices before the sentence is allowed into the package. The JSON and HTML versions are alongside it.

## A second kind of risk event: suspicious sign-ins

[login-risk-pipeline](https://github.com/mustafa-akgul/login-risk-pipeline) turns 31 million sign-in records into risk
events with PySpark. It hands Proofline two files: the events, and a small database with the records of the accounts
involved. The database holds no verdict and no label.

```bash
python -m proofline signin --risk RISK-213113     # one case
python -m proofline signin --all                  # all 25 events in examples/signins
```

> Sign-in LGN-213113 on 2020-02-06 came from RO. Before it, ACC-N2678416925470323109 had 33 successful sign-ins from
> 1 country, none of them from RO.

Proofline does not repeat what the detector said. It collects the records again, applies its own checks, and lists every
reason it cannot confirm under *Missing evidence and uncertainty*. For the 25 example events it confirms 75 of 75 reasons.
That shows the two programs agree on what the records say. It does not show that any of these sign-ins was an attack, and
none of the 25 carries the takeover label of the source.

What had to be added: six read tools, four findings, a plan and the sentences ([`signins.py`](src/proofline/signins.py),
[`domains.py`](src/proofline/domains.py)). The gateway, validation, draft loop, review and audit log are shared with the
invoice case. The sign-in agent has its own role in `policy.json` and cannot read an invoice, and the invoice agent
cannot read a sign-in.

## Let a local model write the sentences

```bash
python -m proofline demo --model qwen2.5:7b     # needs a running Ollama server
```

The model receives one short brief per finding: the topic, the exact numbers, and the ids it may mention. It returns one sentence. Evidence, facts and checks still come from code, so the model cannot pick its own evidence or loosen a check. The verifier then rejects a sentence with a number, id or date that the evidence does not contain, with a legal conclusion, or with a hypothesis worded as a fact. A rejected sentence goes back with the reasons, at most twice, and is withheld after that.

### Measuring a real model

```bash
python -m proofline measure --model qwen2.5:7b --runs 5
```

This counts how many first drafts the verifier rejects, for which reasons, how many are repaired, and how long a sentence takes. It also lists the accepted sentences, because **the verifier does not check meaning**: a sentence with the right numbers in the wrong relation can pass, and only a reader catches it. No result is published here until such a run has been read by a person.

## Pause for the reviewer, continue in another process

```bash
pip install -e ".[graph]"
python -m proofline case start  --out out/case                               # stops at the review
python -m proofline case decide --out out/case --decision request_evidence   # later, in a new process
python -m proofline case decide --out out/case --decision approve
```

[`graph.py`](src/proofline/graph.py) runs the same steps as a LangGraph graph. The review is an `interrupt`, and the state is checkpointed to SQLite as plain values. A test starts, denies, extends and approves one case in five separate processes. Another kills the narrator half way and resumes without collecting the evidence again. A third checks that the graph and the plain state machine produce the same case.

## Status

| Component | Status |
|---|---|
| Synthetic data with planted anomalies | Built, tested (deterministic generation) |
| Policy and tool gateway: identity, role, read-only, purpose, scope, row limit, scope grants | Built, tested |
| Append-only, hash-chained audit log (SHA-256, triggers reject UPDATE and DELETE, tamper detection) | Built, tested |
| Evidence items with provenance; deterministic validation and completeness report | Built, tested |
| Relationship, pattern and timeline analysis | Built, tested (rule-based), for invoices and for sign-ins |
| Claim verifier, including a deliberately hallucinated claim being caught | Built, tested |
| Narrator | Template narrator built. Simulated faulty narrator built for the demo. Ollama narrator built, tested against scripted answers. **Not measured with a real model** |
| Case package (JSON, Markdown, HTML), human review with evidence-request loop | Built, tested. Reviewer is an API call, **no UI** |
| Policy engine | JSON policy evaluated in Python. **Open Policy Agent: design only** |
| Orchestration | Plain state machine by default. LangGraph graph with durable checkpoints built, tested (optional) |
| Tool interface | Local tool registry. **MCP server: design only** |
| Data layer | SQLite. **PostgreSQL, or Trino over Iceberg: design only** |
| Provenance and tracing | Provenance fields and audit log. **OpenLineage and OpenTelemetry export: design only** |
| Graph analysis | Pure Python over invoices. **Graph database (Apache AGE, Neo4j): design only** |
| Upstream detector | Invoices: input contract only. Sign-ins: events from login-risk-pipeline, read from a file. **No live connection** |
| Audit head hash anchored outside the database | **Design only** |

No performance figures are claimed for Proofline. There is no benchmark, no customer and no deployment behind this repository.

## Why these choices

- **The steps do not depend on a framework.** Each step is a plain method. The state machine and the LangGraph graph both call it, and a test holds them to the same result.
- **Policy as data in front of every tool.** Reading `policy.json` is how a reviewer sees what an agent may do. Moving the same rules to OPA keeps the gateway's shape.
- **Verification by recomputation, not by asking a second model.** A fact is accepted because code reproduced it from cited records, which is cheap, repeatable and explainable to a reviewer.
- **Free text is data.** A record in the demo contains a note that tries to instruct the agent. It is flagged, kept as evidence, withheld from the narrator, and has no effect on any finding (tested).
- **A core without dependencies.** The gateway, the verifier and the audit log use the standard library only. LangGraph is an optional extra.

## Tests

`python -m pytest` runs 131 tests:

| File | Tests | Covers |
|---|---|---|
| `test_gateway.py` | 15 | allow and deny reasons, enforcement tools refused, scope, scope grants and cap, row limit, write attempts on the data handle |
| `test_evidence.py` | 14 | provenance, de-duplication, re-verification against source, numeric sanity, completeness, injection-like text |
| `test_verifier.py` | 13 | hallucinated numbers, fabricated ids, legal wording, missing evidence, structural checks, recomputed predicates |
| `test_bookkeeping.py` | 11 | double payment, over-credited invoice, misbooked and unbooked invoices, and the evidence each claim needs |
| `test_llm.py` | 17 | invented numbers, ids, dates and verdicts caught and sent back, unusable answers withheld, what the model may see, Ollama requests and errors |
| `test_signins.py` | 31 | four findings and their opposites, unconfirmed reasons, separate agent roles, swapped countries, ids, addresses and dates caught, events off contract refused |
| `test_graph.py` | 8 | same result as the state machine, review in another process, crash and resume, denied reviewer, no pickles in checkpoints |
| `test_pipeline.py` | 16 | findings and candidates, faulty draft repaired, stubborn narrator withheld, evidence-request loop, role limits on decisions, package contents, HTML escaping, end-to-end demo, reproducibility |
| `test_audit.py` | 4 | chain validity, rejected UPDATE and DELETE, tamper and deletion detection |
| `test_synth.py` | 2 | deterministic generation, planted anomalies present |

The numbers in the demo's claims are also cross-checked against the database in a test.

## Repository layout

```text
src/proofline/
  contracts.py      data contracts (RiskEvent, ToolCall, EvidenceItem, Claim, ...)
  gateway.py        policy and tool gateway, scope grants      policy.json
  tools.py          governed tools (read-only) and refused enforcement tools
  evidence.py       evidence store, provenance, deterministic validation
  analysis.py       findings, timeline, entity graph
  signins.py        suspicious sign-ins: plan, findings, sentences
  domains.py        what to collect and how to read it, per risk category
  narrator.py       template narrator, simulated faulty narrator, LLM narrator
  llm.py            Ollama client (standard library)
  measure.py        counts what the verifier rejects from a real model
  graph.py          LangGraph graph with checkpoints (optional)
  verifier.py       claim-level verification
  investigation.py  controller and human review
  casepkg.py        case package: JSON, Markdown, HTML
  audit.py          hash-chained append-only log
  synth.py          synthetic data with planted anomalies
  cli.py            python -m proofline demo | signin | case | measure | audit-verify
tests/              131 tests
docs/               CASE_STUDY, ARCHITECTURE, VERIFICATION
assets/             diagrams (SVG and PNG), terminal recording
scripts/            regenerates every asset: build_visuals.py, build_terminal.py
examples/           case package produced by the demo, and 25 sign-in events with their records
```

Regenerate the visuals with `python scripts/build_visuals.py` and `python scripts/build_terminal.py` (PNG export uses a locally installed Chrome or Edge).

## Limitations

- The verifier checks numbers, ids, dates, structure and wording. It does not understand a sentence, so a model can still state correct numbers in a wrong relation.
- A graph node that dies half way runs again, so its audit records can appear twice. The checkpoint file holds the case scope and needs the same protection as the audit log.
- When a pattern occurs more than once (two invoices paid twice, for example), the analysis reports the first one only.
- The invoice rules are tuned to planted patterns. The sign-in data is synthesized from real behaviour, and its authors warn against production use. Neither says anything about real-world detection quality.
- A sign-in case shows where a sign-in came from, not who made it. Every sign-in package says so.
- The planner is fixed per risk category; it does not choose tools adaptively.
- Absence of a payment is judged only against the collected transaction records, and the case package says so.
- The audit log is tamper-evident, not tamper-proof: a database owner can drop the triggers, and the chain then reveals the edit. Anchoring the head hash elsewhere is not implemented.
- The legal-wording check is a keyword list. It enforces the decision boundary in this prototype and is not a general solution.
- The injection-text detector is advisory; the protection that matters is structural (free text never reaches the narrator, and every claim is verified against structured evidence).

## Documentation

- [`docs/CASE_STUDY.md`](docs/CASE_STUDY.md): the problem, the approach, decisions and trade-offs, what comes next.
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): components, data contracts, trust boundaries, threat model.
- [`docs/VERIFICATION.md`](docs/VERIFICATION.md): exactly what was run to check this repository, and the results.
