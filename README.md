# Architecture Knowledge Assistant (AKA)

Natural-language Q&A over enterprise architecture knowledge: an application inventory (SQL), a dependency graph, and governance standards (RAG). Answers cite application, technology and policy-clause IDs and respect role-based access.

> **Prototype.** In the default dataset, applications, owners, dependencies and standards are synthetic. Technology versions and support end dates are real ([endoflife.date](https://endoflife.date), MIT). No production experience is claimed.

## Datasets

| | Synthetic bank | GitLab.com services |
|---|---|---|
| Source | Invented (`scripts/generate_data.py`) | Real: [GitLab's public service catalog](https://gitlab.com/gitlab-com/runbooks), MIT |
| Contents | 150 applications, 463 dependencies, 38 standards clauses | 195 services with owning team and tier, 172 declared dependencies |
| Shows | Standards, lifecycle and role masking | Failure impact, ownership and monitoring on real data |

GitLab declares dependencies for only 52 of its services, and publishes no lifecycle, criticality, hosting or version data, so the assistant says "not recorded" instead of guessing. This project is not affiliated with GitLab.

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

`eval/run_eval.py --dataset synthetic|gitlab` asks 42 questions about the synthetic bank or 24 about GitLab. Gold answers are computed from the data (`eval/build_gold.py`, `eval/build_gold_gitlab.py`), and pass/fail from `TARGETS`.

Qwen2.5-7B-Instruct on vLLM, two GPUs (one for the LLM, one for retrieval):

| Metric | Synthetic | GitLab, first run | GitLab, after fixes | Target |
|---|---|---|---|---|
| Routing accuracy | 97.6% | 91.7% | 100% | >= 85% |
| Answer correctness (LLM judge) | 84.5% | 79.2% | 85.4% | >= 85% |
| Fact check (computed, no LLM) | - | 83.3% | 100% | - |
| Evidence recall | 94.3% | 86.7% | 100% | >= 80% |
| Citation presence | 94.4% | 63.2% | 73.7% | >= 90% |
| Citation grounding | 100% | 100% | 100% | 100% |
| Correct refusals | 100% | 80.0% | 100% | 100% |
| Over-refusal | 2.8% | 10.5% | 0% | <= 5% |
| Restricted field leaks | 0% | 0% | 0% | 0% |
| Fallback rate | 0% | 0% | 0% | 0% |
| Median / P95 latency | 5.9 s / 30.2 s | 3.7 s / 6.1 s | 2.9 s / 4.9 s | <= 1 s / <= 3 s |

The assistant was tuned on the synthetic questions. The GitLab questions were written before it had been run on that data, so **the first run is the fairer estimate for new questions**; the later run follows fixes made to those same questions. The judge is the same 7B model and misgrades some answers: it has scored an identical answer 1.0 in one run and 0.5 in the next. Details: `eval/results.md`, `eval/results_gitlab.md`.

## Tracing (optional)

Set `LANGSMITH_TRACING=true` and `LANGSMITH_API_KEY` in `.env` to record each question's routing, tool calls, prompts and answers in LangSmith. It is off by default because it sends that data to an external service. Email addresses and owner fields are masked first, but an owner name written in free text is not.

## Limitations

- Small evaluation sets (42 and 24 questions), mostly synthetic data.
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
python scripts/build_gitlab_db.py    # real GitLab dataset (from the committed snapshot)
pytest -v                            # tests

bash scripts/serve_llm.sh            # vLLM server (needs a GPU; deps in requirements-serve.txt)
python eval/run_eval.py              # benchmark (--dataset gitlab; --allow-fallback runs without the LLM)
streamlit run app/streamlit_app.py   # UI
```

On a Slurm cluster:

```bash
bash scripts/start_app.sh            # UI at http://localhost:8501, with its LLM in a 1-GPU job; Ctrl+C stops both
sbatch scripts/slurm_eval.sbatch     # vLLM and the benchmark in one 2-GPU job
```
