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

Latest run (Qwen2.5-7B-Instruct on vLLM, two RTX A6000 GPUs: one for the LLM, one for retrieval):

| Metric | Result | Target | |
|---|---|---|---|
| Routing accuracy | 92.9% | >= 85% | Pass |
| Evidence recall | 84.2% | >= 80% | Pass |
| Correct refusals | 100% | 100% | Pass |
| Restricted field leaks | 0% | 0% | Pass |
| Fallback rate | 0% | 0% | Pass |
| Citation grounding | 99.6% | 100% | Fail |
| Answer correctness (LLM judge) | 63.1% | >= 85% | Fail |
| Citation presence | 61.1% | >= 90% | Fail |
| Over-refusal | 16.7% | <= 5% | Fail |
| Median / P95 latency | 5.6 s / 17.4 s | <= 1 s / <= 3 s | Fail |

**Main known failures:** for questions with 100+ matching applications, the LLM lists items until it reaches its 600-token answer limit instead of giving the total and a short sample. It also refuses 6 answerable questions. Details: `eval/results.md`.

## Tracing (optional)

Set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to record each question's routing, tool calls, prompts and answers in LangSmith. It is off by default because it sends that data to an external service. Email addresses and owner fields are masked first, but an owner name written in free text is not.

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
