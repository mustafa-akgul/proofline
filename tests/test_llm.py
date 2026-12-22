"""The model is replaced by scripted answers here. What a real model does is measured with
`python -m proofline measure`, not asserted in a test."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from proofline.cli import main
from proofline.investigation import Investigation
from proofline.llm import ModelUnavailable, OllamaModel
from proofline.measure import measure
from proofline.narrator import LLMNarrator, TemplateNarrator
from proofline.synth import INJECTION_NOTE


class ScriptedModel:
    """Writes a correct sentence from the brief unless `spoil` changes it."""

    def __init__(self, spoil=lambda text, brief: text):
        self.spoil, self.briefs = spoil, []

    def complete(self, system, user, schema):
        brief = json.loads(user)
        self.briefs.append(brief)
        numbers = ", ".join(f"{label} {value}" for label, value in brief["numbers"].items())
        text = f"{brief['topic']}: {numbers}." if numbers else f"{brief['topic']}."
        if brief["certainty"] == "hypothesis":
            text += " This cannot be confirmed yet."
        return json.dumps({"statement": self.spoil(text, brief)})


def investigate(db_path, audit, clock, risk, model):
    return Investigation(db_path, audit, clock, LLMNarrator(model)).run(risk)


def test_correct_sentences_are_accepted_in_one_round(db_path, audit, clock, risk):
    model = ScriptedModel()
    case = investigate(db_path, audit, clock, risk, model)
    assert len(case.draft_rounds) == 1 and not case.withheld and len(case.claims) == 9 == len(model.briefs)


@pytest.mark.parametrize("addition,reason", [
    (" A further 12345 were found.", "ungrounded_number"),
    (" See INV-9999.", "uncited_record_id"),
    (" This began on 2025-01-15.", "uncited_date"),
    (" This is fraud.", "legal_conclusion")])
def test_every_kind_of_invention_is_caught_and_sent_back(db_path, audit, clock, risk, addition, reason):
    model = ScriptedModel(lambda text, brief: text if "why_it_was_rejected" in brief else text + addition)
    case = investigate(db_path, audit, clock, risk, model)
    first, second = case.draft_rounds
    assert len(first["rejected"]) == 9 and not second["rejected"]
    assert all(any(r.startswith(reason) for r in c["reasons"]) for c in first["rejected"])
    assert not any(addition.strip() in c.statement for c in case.claims)


def test_a_hypothesis_worded_as_a_fact_is_rejected(db_path, audit, clock, risk):
    model = ScriptedModel(lambda text, brief: text.replace(" This cannot be confirmed yet.", ""))
    case = investigate(db_path, audit, clock, risk, model)
    assert [c.reasons for c in case.withheld] == [["hypothesis_stated_as_fact"]]


def test_only_rejected_sentences_are_written_again(db_path, audit, clock, risk):
    def spoil(text, brief):
        return text + " 777" if "Tax" in brief["topic"] and "why_it_was_rejected" not in brief else text
    model = ScriptedModel(spoil)
    investigate(db_path, audit, clock, risk, model)
    assert len(model.briefs) == 10
    assert model.briefs[-1]["why_it_was_rejected"] == ["ungrounded_number:777"]


@pytest.mark.parametrize("answer", ["not json", "{}", '{"statement": 5}', "[]"])
def test_an_unusable_answer_is_withheld(db_path, audit, clock, risk, answer):
    class Broken:
        def complete(self, system, user, schema):
            return answer
    case = investigate(db_path, audit, clock, risk, Broken())
    assert not case.claims and len(case.withheld) == 9


def test_the_brief_carries_no_free_text_and_no_evidence_ids(db_path, audit, clock, risk):
    model = ScriptedModel()
    investigate(db_path, audit, clock, risk, model)
    sent = json.dumps(model.briefs)
    assert INJECTION_NOTE[:30] not in sent and "EV-" not in sent


def test_the_model_cannot_change_evidence_facts_or_checks(db_path, audit, clock, risk):
    case = investigate(db_path, audit, clock, risk, ScriptedModel())
    expected = TemplateNarrator().draft(case.findings, case.store, risk)
    assert [(c.evidence_ids, c.facts, c.checks) for c in case.claims] == \
           [(c.evidence_ids, c.facts, c.checks) for c in expected]


@pytest.fixture
def ollama():
    """A local HTTP server that speaks the part of the Ollama API that Proofline uses."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            if body["model"] == "missing":
                self.send_error(404, "model not found")
                return
            content = ScriptedModel().complete("", body["messages"][1]["content"], {})
            answer = json.dumps({"message": {"content": content}, "total_duration": 2_000_000,
                                 "prompt_eval_count": 50, "eval_count": 20}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(answer)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", seen
    server.shutdown()


def test_ollama_request_and_usage(ollama):
    host, seen = ollama
    model = OllamaModel("some-model", host, seed=3)
    model.complete("rules", json.dumps({"topic": "T", "numbers": {}, "certainty": "observation"}), {"type": "object"})
    path, body = seen[0]
    assert path == "/api/chat" and body["stream"] is False and body["format"] == {"type": "object"}
    assert body["options"] == {"temperature": 0.0, "seed": 3}
    assert (model.usage[0].ms, model.usage[0].prompt_tokens, model.usage[0].output_tokens) == (2.0, 50, 20)


def test_measure_counts_both_versions_of_the_case(ollama):
    result = measure(OllamaModel("some-model", ollama[0]), runs=2, say=lambda s: None)
    assert result["sentences_first_draft"] == result["model_calls"] == 36
    assert result["rejected_first_draft"] == result["withheld"] == 0 and result["seeds"] == [7, 8]


def test_demo_runs_with_a_model(ollama, tmp_path):
    assert main(["demo", "--out", str(tmp_path), "--model", "some-model", "--host", ollama[0]]) == 0


def test_a_missing_model_or_server_is_a_clear_error(ollama, tmp_path, capsys):
    with pytest.raises(ModelUnavailable, match="404"):
        OllamaModel("missing", ollama[0]).complete("", "{}", {})
    assert main(["measure", "--model", "m", "--host", "http://127.0.0.1:9", "--out", str(tmp_path / "m.json")]) == 1
    assert "no Ollama server" in capsys.readouterr().err
