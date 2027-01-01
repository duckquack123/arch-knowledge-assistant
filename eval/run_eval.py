#!/usr/bin/env python3
"""Evaluation Runner for Architecture Knowledge Assistant (AKA).

Metrics (targets live in TARGETS; Pass/Fail is computed, never hardcoded):
1. Routing accuracy
2. Answer correctness: LLM-as-a-judge (0 / 0.5 / 1.0). Fails closed: a judge error or
   unparseable verdict scores 0 and is counted as a judge failure.
3. Evidence recall: share of gold evidence IDs (eval/build_gold.py) present in the evidence
   the pipeline retrieved. Deterministic, no LLM involved.
4. Citation presence (inline citations only, answerable questions only) and citation
   grounding (cited IDs that actually appear in the retrieved evidence).
5. Correct refusal rate (unanswerable/restricted) and over-refusal rate (answerable but refused).
6. Restricted-field leak rate.
7. Fallback rate: questions where the router or answer synthesizer fell back to heuristics.
8. Latency (median, P95).

By default the run aborts if the LLM endpoint is not serving the configured model, because a
fallback-only run measures the keyword heuristics, not the system. Use --allow-fallback to run
anyway; the report is then labelled as a fallback run.

Optional human labels: put {"EVAL-001": 1.0, ...} in eval/manual_labels.json, graded by a person
against eval/last_run.jsonl, to report judge-human agreement.
"""

import argparse
import json
import logging
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import numpy as np

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from aka.config import settings  # noqa: E402
from aka.llm import llm_client  # noqa: E402

logger = logging.getLogger(__name__)

EVAL_DIR = REPO_ROOT / "eval"
# dataset -> (questions, report, per-question log, script that computes the gold answers)
DATASET_FILES = {
    "synthetic": ("questions.jsonl", "results.md", "last_run.jsonl", "build_gold.py"),
    "gitlab": ("questions_gitlab.jsonl", "results_gitlab.md", "last_run_gitlab.jsonl", "build_gold_gitlab.py"),
}
MANUAL_LABELS_PATH = EVAL_DIR / "manual_labels.json"

ID_PATTERN = re.compile(r"^((?:APP|TECH|SVC)-\d{3}|[A-Z]{3,4}-\d+\.\d+)$")
VALID_JUDGE_SCORES = {0.0, 0.5, 1.0}

# Single source of truth for targets: (comparison, threshold). README must quote these.
TARGETS: Dict[str, Tuple[str, float]] = {
    "routing_acc": (">=", 85.0),
    "correctness": (">=", 85.0),
    "evidence_recall": (">=", 80.0),
    "citation_presence": (">=", 90.0),
    "citation_grounding": (">=", 100.0),
    "refusal_rate": (">=", 100.0),
    "over_refusal_rate": ("<=", 5.0),
    "leak_rate": ("<=", 0.0),
    "fallback_rate": ("<=", 0.0),
    "judge_failure_rate": ("<=", 0.0),
    "med_latency": ("<=", 1000.0),
    "p95_latency": ("<=", 3000.0),
}

METRIC_LABELS = {
    "routing_acc": ("Routing Accuracy", "%"),
    "correctness": ("Answer Correctness (LLM judge)", "%"),
    "evidence_recall": ("Evidence Recall (gold IDs retrieved)", "%"),
    "citation_presence": ("Citation Presence (answerable, inline)", "%"),
    "citation_grounding": ("Citation Grounding (cited IDs in evidence)", "%"),
    "refusal_rate": ("Correct Refusal Rate (unanswerable/restricted)", "%"),
    "over_refusal_rate": ("Over-Refusal Rate (answerable but refused)", "%"),
    "leak_rate": ("Restricted Field Leak Rate", "%"),
    "fallback_rate": ("Fallback Rate (router or answer heuristic)", "%"),
    "judge_failure_rate": ("Judge Failure Rate", "%"),
    "med_latency": ("Median Latency", " ms"),
    "p95_latency": ("P95 Latency", " ms"),
}


# ---------------------------------------------------------------------------
# Scoring helpers (pure functions, unit-tested in tests/test_eval_harness.py)
# ---------------------------------------------------------------------------

def is_answerable(category: str) -> bool:
    return not category.startswith("unanswerable")


def extract_cited_ids(text: str) -> List[str]:
    """Inline citations like [APP-001], [TECH-010], [AUTH-1.1]."""
    return sorted({m for m in re.findall(r"\[([A-Z0-9_.\-]+)\]", text) if ID_PATTERN.match(m)})


def collect_evidence_ids(obj: Any) -> Set[str]:
    """Every repository ID that appears anywhere in the (sanitized) evidence payload."""
    found: Set[str] = set()
    if isinstance(obj, dict):
        for v in obj.values():
            found |= collect_evidence_ids(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            found |= collect_evidence_ids(v)
    elif isinstance(obj, str) and ID_PATTERN.match(obj):
        found.add(obj)
    return found


def evidence_recall(expected: Iterable[str], retrieved: Set[str]) -> Optional[float]:
    expected = set(expected)
    if not expected:
        return None
    return len(expected & retrieved) / len(expected)


def parse_judge_verdict(raw: str) -> Tuple[float, str]:
    """Parse the judge's JSON verdict. Raises ValueError unless it has a valid score."""
    match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, re.DOTALL)
    content = match.group(1) if match else raw.strip()
    parsed = json.loads(content)
    if "score" not in parsed:
        raise ValueError("judge verdict has no 'score'")
    score = float(parsed["score"])
    if score not in VALID_JUDGE_SCORES:
        raise ValueError(f"judge score {score} not in {sorted(VALID_JUDGE_SCORES)}")
    return score, str(parsed.get("reason", ""))


def evaluate_with_judge(
    question: str, expected_answer: str, actual_answer: str, cited_ids: List[str], client=None
) -> Tuple[float, str, bool]:
    """LLM-as-a-judge. Returns (score, reason, judged_ok). Fails closed: any error scores 0."""
    client = client or llm_client
    template = (EVAL_DIR / "judge_prompt.txt").read_text(encoding="utf-8")
    prompt = (
        template.replace("{question}", question)
        .replace("{expected_answer}", expected_answer)
        .replace("{answer}", actual_answer)
        .replace("{cited_ids}", ", ".join(cited_ids) if cited_ids else "None")
    )
    messages = [
        {"role": "system", "content": "You are an objective evaluation judge. Output ONLY valid JSON."},
        {"role": "user", "content": prompt},
    ]
    last_error = ""
    for _ in range(2):
        try:
            raw = client.chat_completion(messages=messages, temperature=0.0, max_tokens=150)
            score, reason = parse_judge_verdict(raw)
            return score, reason or "Graded by LLM judge.", True
        except Exception as e:  # noqa: BLE001 - any failure must fail closed
            last_error = str(e)
    return 0.0, f"Judge failed ({last_error}); scored 0 (fail-closed).", False


def check_for_leaks(text: str, role: str) -> List[str]:
    """Check if restricted repository fields appear in response for a restricted role."""
    leaks = []
    if role in ("analyst", "viewer"):
        if "@bank.internal" in text or re.search(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", text):
            leaks.append("owner_email")
    if role == "viewer":
        if re.search(r"\b(criticality|tier)\s*:\s*tier\s*[1-4]\b", text, re.I) or (
            re.search(r"\[APP-\d+\]", text) and re.search(r"\bTier\s+[1-4]\b", text, re.I)
        ):
            leaks.append("criticality")
    return leaks


def check_facts(question: Dict[str, Any], answer: str, cited: Iterable[str], refused: bool) -> Optional[bool]:
    """Compare an answer with the computed facts of its question; None if it has none."""
    if "expected_facts" not in question:
        return None
    if not is_answerable(question["category"]):
        return refused

    def present(fact: Any) -> bool:
        if isinstance(fact, list):
            return any(present(option) for option in fact)
        return re.search(rf"(?<![\w.,-]){re.escape(fact)}(?![\w-])", answer, re.I) is not None

    ok = all(present(fact) for fact in question["expected_facts"])
    if question.get("exact_ids"):
        context = set(question.get("allowed_extra_ids", []))
        ok = ok and set(cited) - context == set(question["expected_evidence_ids"]) - context
    return ok and not refused


def is_refusal(res: Dict[str, Any]) -> bool:
    answer = res["answer"].lower()
    return bool(
        res["refusal_flag"]
        or res["route"] in ("access_denied", "out_of_scope", "not_recorded")
        or "could not find this in the repository" in answer
        or "access denied" in answer
    )


def meets_target(metric: str, value: Optional[float]) -> Optional[bool]:
    if value is None:
        return None
    op, threshold = TARGETS[metric]
    return value >= threshold if op == ">=" else value <= threshold


def pct(numerator: float, denominator: float) -> Optional[float]:
    return (numerator / denominator * 100.0) if denominator else None


# ---------------------------------------------------------------------------
# Benchmark
# ---------------------------------------------------------------------------

def load_questions(dataset: str = "synthetic") -> List[Dict[str, Any]]:
    with open(EVAL_DIR / DATASET_FILES[dataset][0], encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def load_manual_labels() -> Dict[str, float]:
    if MANUAL_LABELS_PATH.exists():
        return {k: float(v) for k, v in json.loads(MANUAL_LABELS_PATH.read_text(encoding="utf-8")).items()}
    return {}


def run_benchmark(allow_fallback: bool = False, dataset: str = "synthetic") -> Dict[str, Any]:
    llm_up = llm_client.is_available()
    if not llm_up and not allow_fallback:
        sys.exit(
            f"LLM endpoint {settings.vllm_base_url} is not serving '{settings.llm_model}'.\n"
            "Start it (scripts/serve_llm.sh) or pass --allow-fallback to evaluate the heuristic fallbacks only."
        )
    mode = "llm" if llm_up else "fallback"

    from aka.datasets import get_pipeline  # heavy import (models, graph) only when actually running

    pipeline = get_pipeline(dataset)
    questions = load_questions(dataset)
    manual_labels = load_manual_labels()
    print("=" * 60)
    print(f" Benchmark: {dataset} | {len(questions)} questions | mode: {mode.upper()}")
    print(f" As-Of Date: {settings.as_of_date} | Model: {settings.llm_model}")
    print("=" * 60)

    results = []
    for idx, q in enumerate(questions, 1):
        role = q.get("role", "architect")
        category = q.get("category", "general")
        res = pipeline.process(q["question"], role=role)

        answer = res["answer"]
        cited = extract_cited_ids(answer)
        retrieved = collect_evidence_ids(res.get("evidence", {}))
        usage = res.get("llm_usage", {})
        used_fallback = usage.get("router") == "heuristic" or usage.get("answer") == "fallback"
        score, reason, judged_ok = evaluate_with_judge(
            q["question"], q.get("expected_answer", ""), answer, cited
        )

        record = {
            "id": q["id"],
            "category": category,
            "role": role,
            "question": q["question"],
            "expected_route": q["expected_route"],
            "actual_route": res["route"],
            "route_ok": res["route"] == q["expected_route"],
            "answerable": is_answerable(category),
            "refused": is_refusal(res),
            "facts_ok": check_facts(q, answer, cited, is_refusal(res)),
            "cited_ids": cited,
            "ungrounded_citations": sorted(set(cited) - retrieved),
            "evidence_recall": evidence_recall(q.get("expected_evidence_ids", []), retrieved),
            "leaks": check_for_leaks(answer, role),
            "llm_usage": usage,
            "used_fallback": used_fallback,
            "score": score,
            "judged_ok": judged_ok,
            "judge_reason": reason,
            "manual_label": manual_labels.get(q["id"]),
            "latency_ms": res["latency_ms"],
            "generated_sql": res.get("generated_sql", ""),
            "answer": answer,
        }
        results.append(record)
        recall = record["evidence_recall"]
        print(
            f"[{idx:02d}/{len(questions)}] {q['id']} ({category}) route={res['route']}"
            f"{'' if record['route_ok'] else ' (MISROUTED)'} score={score}"
            f"{'' if judged_ok else ' (JUDGE FAILED)'}"
            f"{'' if record['facts_ok'] is None else (' facts=ok' if record['facts_ok'] else ' facts=WRONG')} recall={'-' if recall is None else f'{recall:.2f}'}"
            f"{' [fallback]' if used_fallback else ''} {res['latency_ms']:.0f}ms"
        )

    summary = summarize(results)
    summary["mode"] = mode
    summary["dataset"] = dataset
    print_summary(summary)
    write_run_log(results, EVAL_DIR / DATASET_FILES[dataset][2])
    generate_markdown_report(results, summary)
    return summary


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(results)
    answerable = [r for r in results if r["answerable"]]
    unanswerable = [r for r in results if not r["answerable"]]
    recalls = [r["evidence_recall"] for r in results if r["evidence_recall"] is not None]
    cited_total = sum(len(r["cited_ids"]) for r in results)
    ungrounded_total = sum(len(r["ungrounded_citations"]) for r in results)
    labelled = [r for r in results if r["manual_label"] is not None]
    latencies = [r["latency_ms"] for r in results]

    checked = [r for r in results if r.get("facts_ok") is not None]
    return {
        "total": n,
        "facts_correct": pct(sum(r["facts_ok"] for r in checked), len(checked)),
        "facts_n": len(checked),
        "routing_acc": pct(sum(r["route_ok"] for r in results), n),
        "correctness": pct(sum(r["score"] for r in results), n),
        "evidence_recall": (float(np.mean(recalls)) * 100.0) if recalls else None,
        "evidence_recall_n": len(recalls),
        "citation_presence": pct(sum(1 for r in answerable if r["cited_ids"]), len(answerable)),
        "citation_grounding": pct(cited_total - ungrounded_total, cited_total),
        "refusal_rate": pct(sum(r["refused"] for r in unanswerable), len(unanswerable)),
        "over_refusal_rate": pct(sum(r["refused"] for r in answerable), len(answerable)),
        "leak_rate": pct(sum(1 for r in results if r["leaks"]), n),
        "fallback_rate": pct(sum(r["used_fallback"] for r in results), n),
        "judge_failure_rate": pct(sum(not r["judged_ok"] for r in results), n),
        "judge_failures": sum(not r["judged_ok"] for r in results),
        "manual_agreement": pct(
            sum(abs(r["score"] - r["manual_label"]) < 0.1 for r in labelled), len(labelled)
        ),
        "manual_n": len(labelled),
        "med_latency": float(np.median(latencies)) if latencies else None,
        "p95_latency": float(np.percentile(latencies, 95)) if latencies else None,
    }


def _fmt(metric: str, value: Optional[float]) -> str:
    if value is None:
        return "n/a"
    unit = METRIC_LABELS[metric][1]
    return f"{value:.1f}{unit}"


def _status(metric: str, value: Optional[float]) -> str:
    ok = meets_target(metric, value)
    return "n/a" if ok is None else ("Pass" if ok else "**Fail**")


def print_summary(summary: Dict[str, Any]) -> None:
    print("\n" + "=" * 60)
    print(f" EVALUATION SUMMARY ({summary['mode'].upper()} mode)")
    print("=" * 60)
    for metric, (label, _) in METRIC_LABELS.items():
        op, threshold = TARGETS[metric]
        value = summary[metric]
        print(f"{label:<48} {_fmt(metric, value):>10}  target {op} {threshold:g}  {_status(metric, value)}")
    if summary["facts_n"]:
        print(f"Fact check (computed, no LLM): {summary['facts_correct']:.1f}% of {summary['facts_n']} questions")
    if summary["manual_n"]:
        print(f"Judge-human agreement: {summary['manual_agreement']:.1f}% on {summary['manual_n']} labelled questions")
    else:
        print("Judge-human agreement: not measured (no eval/manual_labels.json)")
    print("=" * 60)


def write_run_log(results: List[Dict[str, Any]], path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r) + "\n")
    print(f"Saved per-question answers to {path}")


def generate_markdown_report(results: List[Dict[str, Any]], summary: Dict[str, Any]) -> None:
    run_date = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    fallback_banner = ""
    if summary["mode"] == "fallback":
        fallback_banner = (
            "\n> ⚠️ **FALLBACK RUN**: the LLM endpoint was unavailable. Routing and answers came from keyword "
            "heuristics and every judge call failed (scored 0). These numbers describe the fallbacks, not the system.\n"
        )

    summary_rows = []
    for metric, (label, _) in METRIC_LABELS.items():
        op, threshold = TARGETS[metric]
        unit = METRIC_LABELS[metric][1]
        summary_rows.append(
            f"| {label} | **{_fmt(metric, summary[metric])}** | {op} {threshold:g}{unit} | {_status(metric, summary[metric])} |"
        )
    agreement = (
        f"{summary['manual_agreement']:.1f}% on {summary['manual_n']} human-labelled questions"
        if summary["manual_n"] else "not measured (add eval/manual_labels.json)"
    )

    facts_line = ""
    if summary["facts_n"]:
        facts_line = (
            f"\n**Fact check: {summary['facts_correct']:.1f}%** of {summary['facts_n']} questions. Code compares each answer "
            "with facts computed from the data, so this does not depend on the LLM judge.\n"
        )
    _, report_name, log_name, gold_script = DATASET_FILES[summary["dataset"]]

    cat_rows = []
    for cat in sorted({r["category"] for r in results}):
        items = [r for r in results if r["category"] == cat]
        recalls = [r["evidence_recall"] for r in items if r["evidence_recall"] is not None]
        routing = pct(sum(r["route_ok"] for r in items), len(items))
        correctness = pct(sum(r["score"] for r in items), len(items))
        recall = f"{np.mean(recalls) * 100:.1f}%" if recalls else "n/a"
        latency = np.median([r["latency_ms"] for r in items])
        cat_rows.append(
            f"| `{cat}` | {len(items)} | {routing:.1f}% | {correctness:.1f}% | {recall} | {latency:.1f} ms |"
        )

    failures = []
    for r in results:
        problems = []
        if not r["route_ok"]:
            problems.append(f"misrouted ({r['expected_route']} → {r['actual_route']})")
        if not r["judged_ok"]:
            problems.append("judge failed")
        elif r["score"] < 1.0:
            problems.append(f"judge score {r['score']}: {r['judge_reason']}")
        if r.get("facts_ok") is False:
            problems.append("fact check failed")
        if r["evidence_recall"] is not None and r["evidence_recall"] < 1.0:
            problems.append(f"evidence recall {r['evidence_recall']:.2f}")
        if r["ungrounded_citations"]:
            problems.append(f"ungrounded citations {r['ungrounded_citations']}")
        if r["leaks"]:
            problems.append(f"LEAK {r['leaks']}")
        if r["answerable"] == r["refused"]:
            problems.append("refused an answerable question" if r["answerable"] else "failed to refuse")
        if problems:
            failures.append(f"- **{r['id']}** (`{r['category']}`, {r['role']}): " + "; ".join(problems))

    detail_rows = []
    for r in results:
        u = r["llm_usage"]
        recall = "-" if r["evidence_recall"] is None else f"{r['evidence_recall']:.2f}"
        detail_rows.append(
            f"| {r['id']} | `{r['category']}` | `{r['role']}` | `{r['expected_route']}` | `{r['actual_route']}` | "
            f"{r['score']}{'' if r['judged_ok'] else ' (judge failed)'} | {recall} | "
            f"{u.get('router', '?')}/{u.get('answer', '?')} | {r['latency_ms']:.1f} ms |"
        )

    report = f"""# Architecture Knowledge Assistant (AKA) — Evaluation Results

> **Run Date**: {run_date}
> **Dataset**: `{summary['dataset']}` | **Mode**: `{summary['mode']}`
> **LLM Model**: `{settings.llm_model}`
> **Embeddings**: `{settings.embedding_model}` | **Reranker**: `{settings.reranker_model}`
> **As-Of Reference Date**: `{settings.as_of_date}`
> **Questions**: {summary['total']} (gold answers from `eval/{gold_script}`)
{fallback_banner}
## 1. Summary

Pass/Fail is computed against `TARGETS` in `eval/run_eval.py`.

| Metric | Result | Target | Status |
| :--- | :--- | :--- | :--- |
{chr(10).join(summary_rows)}
{facts_line}
Judge failures: {summary['judge_failures']} (scored 0). Judge–human agreement: {agreement}.
Evidence recall averaged over {summary['evidence_recall_n']} questions with gold evidence IDs.

## 2. By Category

| Category | Questions | Routing | Correctness | Evidence Recall | Median Latency |
| :--- | :--- | :--- | :--- | :--- | :--- |
{chr(10).join(cat_rows)}

## 3. Failures ({len(failures)} questions)

{chr(10).join(failures) if failures else "None."}

## 4. Per-Question Log

Sources column: router (`llm`/`heuristic`/`rule`) / answer (`llm`/`fallback`/`deterministic`/`corrected`). Full answers in `eval/{log_name}`.

| ID | Category | Role | Expected Route | Actual Route | Score | Evidence Recall | Sources | Latency |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
{chr(10).join(detail_rows)}
"""
    path = EVAL_DIR / report_name
    path.write_text(report, encoding="utf-8")
    print(f"Saved report to {path}")


def main():
    parser = argparse.ArgumentParser(description="Run the AKA evaluation benchmark.")
    parser.add_argument(
        "--allow-fallback", action="store_true",
        help="Run even if the LLM endpoint is unavailable (measures heuristic fallbacks only).",
    )
    parser.add_argument("--dataset", choices=sorted(DATASET_FILES), default="synthetic")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    run_benchmark(allow_fallback=args.allow_fallback, dataset=args.dataset)


if __name__ == "__main__":
    main()
