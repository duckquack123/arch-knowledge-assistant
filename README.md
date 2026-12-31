# Architecture Knowledge Assistant (AKA)

Natural-language Q&A over enterprise architecture knowledge: an application inventory (SQL), a dependency graph, and governance standards (RAG). Answers cite application, technology and policy-clause IDs and respect role-based access.

> **Prototype.** Applications, owners, dependencies and standards are synthetic. Technology versions and support end dates are real ([endoflife.date](https://endoflife.date), MIT). No production experience is claimed.

## How it works

```
question + role -> governance pre-check -> router -> SQL | Graph | RAG | Hybrid -> sanitizer -> grounded answer + audit log
```

- **SQL**: LLM text-to-SQL, validated with `sqlglot` (single `SELECT`, no comments or PRAGMAs, `LIMIT 200`, read-only DB).
- **Graph**: NetworkX (150 apps, 463 edges) for blast radius, upstream dependencies and shortest paths.
- **RAG**: standards chunked by clause; BGE-M3 dense + BM25 fused with RRF, reranked by BGE-reranker-v2-m3.
- **Hybrid**: retrieves policy clauses first, then feeds their criteria into the SQL step.
- **Governance**: roles `architect`, `analyst`, `viewer`. Queries are rewritten onto masked views, so restricted columns are refused rather than returned empty. Retrieved text is treated as data, which defends against the injected directive in clause `GOV-2.1`.

## Evaluation

`eval/run_eval.py` runs 42 questions; gold answers come from `eval/build_gold.py`. Pass/fail is computed from `TARGETS` in that file.

Latest run (Qwen2.5-7B-Instruct on vLLM, one A30 for the LLM and one for retrieval):

| Metric | Result | Target | |
|---|---|---|---|
| Routing accuracy | 92.9% | >= 85% | Pass |
| Evidence recall | 84.2% | >= 80% | Pass |
| Citation grounding | 100% | 100% | Pass |
| Correct refusals | 100% | 100% | Pass |
| Restricted field leaks | 0% | 0% | Pass |
| Answer correctness (LLM judge) | 67.9% | >= 85% | Fail |
| Citation presence | 55.6% | >= 90% | Fail |
| Over-refusal | 16.7% | <= 5% | Fail |
| Fallback rate | 16.7% | 0% | Fail |
| Median / P95 latency | 10.9 s / 37.6 s | <= 1 s / <= 3 s | Fail |

**Known cause of failures:** for 7 questions the evidence sent to the LLM exceeds its 8192-token context, so the answer step falls back to a heuristic. Evidence needs to be capped before synthesis. Details: `eval/results.md`.

## Limitations

- Synthetic data; 42-question evaluation set.
- Roles come from a UI dropdown, with no real authentication.
- No live CMDB integration.
- The router can misclassify ambiguous queries.

## Quickstart

```bash
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt && pip install -e .
cp .env.example .env

python scripts/generate_data.py      # synthetic data
python scripts/build_index.py        # RAG index
pytest -v                            # tests

bash scripts/serve_llm.sh            # vLLM server (needs a GPU; deps in requirements-serve.txt)
python eval/run_eval.py              # benchmark (--allow-fallback runs without the LLM)
streamlit run app/streamlit_app.py   # UI
```

On a Slurm cluster, `sbatch scripts/slurm_eval.sbatch` starts vLLM and runs the benchmark in one job.
