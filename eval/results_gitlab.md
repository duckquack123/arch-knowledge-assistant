# Architecture Knowledge Assistant (AKA) — Evaluation Results

> **Run Date**: 2027-01-01 10:16 UTC
> **Dataset**: `gitlab` | **Mode**: `llm`
> **LLM Model**: `Qwen/Qwen2.5-7B-Instruct`
> **Embeddings**: `BAAI/bge-m3` | **Reranker**: `BAAI/bge-reranker-v2-m3`
> **As-Of Reference Date**: `2026-11-15`
> **Questions**: 24 (gold answers from `eval/build_gold_gitlab.py`)

## 1. Summary

Pass/Fail is computed against `TARGETS` in `eval/run_eval.py`.

| Metric | Result | Target | Status |
| :--- | :--- | :--- | :--- |
| Routing Accuracy | **100.0%** | >= 85% | Pass |
| Answer Correctness (LLM judge) | **85.4%** | >= 85% | Pass |
| Evidence Recall (gold IDs retrieved) | **100.0%** | >= 80% | Pass |
| Citation Presence (answerable, inline) | **73.7%** | >= 90% | **Fail** |
| Citation Grounding (cited IDs in evidence) | **100.0%** | >= 100% | Pass |
| Correct Refusal Rate (unanswerable/restricted) | **100.0%** | >= 100% | Pass |
| Over-Refusal Rate (answerable but refused) | **0.0%** | <= 5% | Pass |
| Restricted Field Leak Rate | **0.0%** | <= 0% | Pass |
| Fallback Rate (router or answer heuristic) | **0.0%** | <= 0% | Pass |
| Judge Failure Rate | **0.0%** | <= 0% | Pass |
| Median Latency | **2918.2 ms** | <= 1000 ms | **Fail** |
| P95 Latency | **4857.5 ms** | <= 3000 ms | **Fail** |

**Fact check: 100.0%** of 24 questions. Code compares each answer with facts computed from the data, so this does not depend on the LLM judge.

Judge failures: 0 (scored 0). Judge–human agreement: not measured (add eval/manual_labels.json).
Evidence recall averaged over 15 questions with gold evidence IDs.

## 2. By Category

| Category | Questions | Routing | Correctness | Evidence Recall | Median Latency |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `graph` | 9 | 100.0% | 83.3% | 100.0% | 3585.9 ms |
| `sql` | 10 | 100.0% | 100.0% | 100.0% | 2946.1 ms |
| `unanswerable_not_recorded` | 4 | 100.0% | 50.0% | n/a | 355.3 ms |
| `unanswerable_oos` | 1 | 100.0% | 100.0% | n/a | 1908.8 ms |

## 3. Failures (5 questions)

- **GL-011** (`graph`, architect): judge score 0.5: The answer correctly identifies the number of services affected and lists some of them, but it does not include all the services as specified in the target evidence. Additionally, it incorrectly includes 'Consul (root app)' which is not listed in the expected answer.
- **GL-018** (`graph`, architect): judge score 0.5: The answer provides a detailed dependency chain which is correct, but it does not directly state that the ledger service depends on Consul through a declared path of 4 steps as required by the question. It also includes redundant information about the service-catalog and metrics-catalog mentions.
- **GL-019** (`graph`, architect): judge score 0.5: The answer is mostly accurate but introduces an irrelevant detail about GitLab declaring dependencies for only some services, which is not relevant to the question about PlantUML and Vault.
- **GL-020** (`unanswerable_not_recorded`, architect): judge score 0.0: The answer provides information about the service catalog which contradicts the expected answer and does not cite any evidence IDs.
- **GL-022** (`unanswerable_not_recorded`, architect): judge score 0.0: The answer provides additional information not aligned with the expected response, which states that the catalog does not record this information.

## 4. Per-Question Log

Sources column: router (`llm`/`heuristic`/`rule`) / answer (`llm`/`fallback`/`deterministic`/`corrected`). Full answers in `eval/last_run_gitlab.jsonl`.

| ID | Category | Role | Expected Route | Actual Route | Score | Evidence Recall | Sources | Latency |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| GL-001 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 3587.4 ms |
| GL-002 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3110.3 ms |
| GL-003 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 2312.5 ms |
| GL-004 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 5728.1 ms |
| GL-005 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 2265.9 ms |
| GL-006 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 2761.8 ms |
| GL-007 | `sql` | `architect` | `sql` | `sql` | 1.0 | - | llm/llm | 2782.0 ms |
| GL-008 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 2757.2 ms |
| GL-009 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3249.3 ms |
| GL-010 | `sql` | `architect` | `sql` | `sql` | 1.0 | 1.00 | llm/llm | 3371.7 ms |
| GL-011 | `graph` | `architect` | `graph` | `graph` | 0.5 | 1.00 | llm/llm | 4830.3 ms |
| GL-012 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 2855.7 ms |
| GL-013 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 3585.9 ms |
| GL-014 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 4738.9 ms |
| GL-015 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 2980.7 ms |
| GL-016 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/llm | 3438.9 ms |
| GL-017 | `graph` | `architect` | `graph` | `graph` | 1.0 | 1.00 | llm/deterministic | 1217.0 ms |
| GL-018 | `graph` | `architect` | `graph` | `graph` | 0.5 | 1.00 | llm/llm | 4862.2 ms |
| GL-019 | `graph` | `architect` | `graph` | `graph` | 0.5 | 1.00 | llm/deterministic | 4214.1 ms |
| GL-020 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 0.0 | - | rule/deterministic | 1.5 ms |
| GL-021 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 1.0 | - | llm/deterministic | 709.1 ms |
| GL-022 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 0.0 | - | rule/deterministic | 0.3 ms |
| GL-023 | `unanswerable_not_recorded` | `architect` | `not_recorded` | `not_recorded` | 1.0 | - | llm/deterministic | 1115.9 ms |
| GL-024 | `unanswerable_oos` | `architect` | `out_of_scope` | `out_of_scope` | 1.0 | - | llm/deterministic | 1908.8 ms |
