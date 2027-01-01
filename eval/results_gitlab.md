# Architecture Knowledge Assistant (AKA) — Evaluation Results

> **Run Date**: 2027-01-01 06:47 UTC
> **Dataset**: `gitlab` | **Mode**: `llm`
> **LLM Model**: `Qwen/Qwen2.5-7B-Instruct`
> **Embeddings**: `BAAI/bge-m3` | **Reranker**: `BAAI/bge-reranker-v2-m3`
> **As-Of Reference Date**: `2026-11-15`
> **Questions**: 24 (gold answers from `eval/build_gold_gitlab.py`)

## 1. Summary

Pass/Fail is computed against `TARGETS` in `eval/run_eval.py`.

| Metric | Result | Target | Status |
| :--- | :--- | :--- | :--- |
| Routing Accuracy | **91.7%** | >= 85% | Pass |
| Answer Correctness (LLM judge) | **79.2%** | >= 85% | **Fail** |
| Evidence Recall (gold IDs retrieved) | **86.7%** | >= 80% | Pass |
| Citation Presence (answerable, inline) | **63.2%** | >= 90% | **Fail** |
| Citation Grounding (cited IDs in evidence) | **100.0%** | >= 100% | Pass |
| Correct Refusal Rate (unanswerable/restricted) | **80.0%** | >= 100% | **Fail** |
| Over-Refusal Rate (answerable but refused) | **10.5%** | <= 5% | **Fail** |
| Restricted Field Leak Rate | **0.0%** | <= 0% | Pass |
| Fallback Rate (router or answer heuristic) | **0.0%** | <= 0% | Pass |
| Judge Failure Rate | **0.0%** | <= 0% | Pass |
| Median Latency | **3728.8 ms** | <= 1000 ms | **Fail** |
| P95 Latency | **6064.3 ms** | <= 3000 ms | **Fail** |

**Fact check: 83.3%** of 24 questions. Code compares each answer with facts computed from the data, so this does not depend on the LLM judge.

Judge failures: 0 (scored 0). Judge–human agreement: not measured (add eval/manual_labels.json).
Evidence recall averaged over 15 questions with gold evidence IDs.

## 2. By Category

| Category | Questions | Routing | Correctness | Evidence Recall | Median Latency |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `graph` | 9 | 100.0% | 77.8% | 100.0% | 4189.8 ms |
| `sql` | 10 | 90.0% | 90.0% | 66.7% | 3576.6 ms |
| `unanswerable_not_recorded` | 4 | 75.0% | 50.0% | n/a | 850.4 ms |
| `unanswerable_oos` | 1 | 100.0% | 100.0% | n/a | 773.5 ms |

## 3. Failures (7 questions)

- **GL-006** (`sql`, architect): misrouted (sql → not_recorded); fact check failed; evidence recall 0.00; refused an answerable question
- **GL-010** (`sql`, architect): judge score 0.0: The answer hallucinates facts not in the evidence and does not provide a direct answer to the question.; fact check failed; evidence recall 0.00; refused an answerable question
- **GL-011** (`graph`, architect): judge score 0.5: The answer correctly identifies the number of affected services and lists some of them, but it does not include all the services mentioned in the target evidence and incorrectly includes 'Consul (root app)' which is not listed in the expected answer.
- **GL-015** (`graph`, architect): judge score 0.0: The answer includes several dependencies that are not mentioned in the target evidence and contradicts the expected answer by listing incorrect dependencies.; fact check failed
- **GL-019** (`graph`, architect): judge score 0.5: The answer is mostly accurate but introduces an irrelevant detail about GitLab declaring dependencies for only some services, which is not relevant to the question about PlantUML and Vault.
- **GL-020** (`unanswerable_not_recorded`, architect): judge score 0.0: The answer provides information about the service catalog which contradicts the expected answer and does not cite any evidence IDs.
- **GL-022** (`unanswerable_not_recorded`, architect): misrouted (not_recorded → sql); judge score 0.0: The answer provides a list of services that are not supported by the evidence and contradicts the expected answer which states that the catalog does not record this information.; fact check failed; failed to refuse

## 4. Per-Question Log

Sources column: router (`llm`/`heuristic`) / answer (`llm`/`fallback`/`deterministic`/`corrected`). Full answers in `eval/last_run_gitlab.jsonl`.

| ID | Category | Role | Expected Route | Actual Route | Score | Evidence Recall | Sources | Latency |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| GL-001 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 4127.2 ms |
| GL-002 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3736.1 ms |
| GL-003 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 2714.2 ms |
| GL-004 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 6077.7 ms |
| GL-005 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 2691.8 ms |
| GL-006 | `sql` | `architect` | `sql` | `not_recorded` | 1.0 | 0.00 | llm/deterministic | 802.3 ms |
| GL-007 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 3301.0 ms |
| GL-008 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3431.6 ms |
| GL-009 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3843.5 ms |
| GL-010 | `sql` | `architect` | `sql` | `sql` | 0.0 | 0.00 | llm/deterministic | 3721.6 ms |
| GL-011 | `graph` | `architect` | `graph` | `graph` | 0.5 | 1.00 | llm/llm | 5735.5 ms |
| GL-012 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 3937.1 ms |
| GL-013 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 4173.8 ms |
| GL-014 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 5731.1 ms |
| GL-015 | `graph` | `architect` | `graph` | `graph` | 0.0 | 1.00 | llm/llm | 5401.1 ms |
| GL-016 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 4189.8 ms |
| GL-017 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/deterministic | 1477.7 ms |
| GL-018 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 5988.3 ms |
| GL-019 | `graph` | `architect` | `graph` | `graph` | 0.5 | 1.00 | llm/deterministic | 1765.4 ms |
| GL-020 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 0.0 | - | llm/deterministic | 851.1 ms |
| GL-021 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 1.0 | - | llm/deterministic | 848.9 ms |
| GL-022 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `sql` | 0.0 | - | llm/llm | 6629.4 ms |
| GL-023 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 1.0 | - | llm/deterministic | 849.7 ms |
| GL-024 | `unanswerable_oos` | `architect` | `out_of_scope` | `out_of_scope` | 1.0 | - | llm/deterministic | 773.5 ms |
