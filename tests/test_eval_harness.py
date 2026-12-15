"""Tests for the evaluation harness: fail-closed judging, computed targets, evidence recall,
and LLM-fallback tracking in the router and answer synthesizer."""
import importlib.util
from pathlib import Path

import pytest

from aka.answer import AnswerSynthesizer
from aka.router import Router

_spec = importlib.util.spec_from_file_location(
    "run_eval", Path(__file__).resolve().parent.parent / "eval" / "run_eval.py"
)
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)


class _StubClient:
    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, 0

    def chat_completion(self, **kwargs):
        self.calls += 1
        if self.error:
            raise self.error
        return self.reply


def test_judge_fails_closed_on_error():
    client = _StubClient(error=ConnectionError("down"))
    score, reason, ok = run_eval.evaluate_with_judge("q", "exp", "[APP-001] answer", ["APP-001"], client=client)
    assert (score, ok) == (0.0, False)
    assert client.calls == 2  # one retry, then fail closed


@pytest.mark.parametrize("reply", ['{"reason": "no score"}', '{"score": 0.7}', "not json"])
def test_judge_rejects_invalid_verdicts(reply):
    score, _, ok = run_eval.evaluate_with_judge("q", "exp", "a", [], client=_StubClient(reply=reply))
    assert (score, ok) == (0.0, False)


def test_judge_accepts_valid_verdict():
    reply = '```json\n{"score": 0.5, "reason": "partial"}\n```'
    assert run_eval.evaluate_with_judge("q", "e", "a", [], client=_StubClient(reply=reply)) == (0.5, "partial", True)


def test_targets_are_computed_not_hardcoded():
    assert run_eval.meets_target("routing_acc", 73.8) is False
    assert run_eval.meets_target("routing_acc", 85.0) is True
    assert run_eval.meets_target("p95_latency", 6622.3) is False
    assert run_eval.meets_target("leak_rate", 0.0) is True
    assert run_eval.meets_target("correctness", None) is None


def test_evidence_collection_and_recall():
    evidence = {"sql_result": {"rows": [{"id": "APP-001", "name": "x"}, {"id": "APP-002"}]},
                "standards": {"clauses": [{"clause_id": "EOL-1.4", "body": "mentions APP-999 inline"}]}}
    ids = run_eval.collect_evidence_ids(evidence)
    assert ids == {"APP-001", "APP-002", "EOL-1.4"}
    assert run_eval.evidence_recall(["APP-001", "APP-003"], ids) == 0.5
    assert run_eval.evidence_recall([], ids) is None


def test_citations_only_count_inline_ids():
    assert run_eval.extract_cited_ids("See [APP-001] and [EOL-1.4], not APP-002 or [foo]") == ["APP-001", "EOL-1.4"]


def test_router_marks_heuristic_fallback(monkeypatch):
    from aka import router as router_mod

    def boom(**kwargs):
        raise ConnectionError("llm down")

    monkeypatch.setattr(router_mod.llm_client, "chat_completion", boom)
    assert Router().route_query("How many apps per business unit?").source == "heuristic"


def test_answer_source_reports_fallback(monkeypatch):
    from aka import answer as answer_mod

    def boom(**kwargs):
        raise ConnectionError("llm down")

    monkeypatch.setattr(answer_mod.llm_client, "chat_completion", boom)
    synth = AnswerSynthesizer()
    evidence = {"sql_result": {"rows": [{"id": "APP-001"}]}}
    assert synth.synthesize("q", "sql", evidence)[1] == "fallback"
    assert synth.synthesize("q", "sql", {"sql_result": {"rows": []}})[1] == "deterministic"
    assert synth.synthesize("q", "out_of_scope", {})[1] == "deterministic"
