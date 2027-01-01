#!/usr/bin/env bash
# Run the AKA benchmark on a Slurm GPU node: start vLLM, wait until it serves the model,
# run eval/run_eval.py against it, then stop vLLM. Everything runs inside one job, so no
# cross-node networking is needed.
#
# Usage (from the repo root):
#   sbatch scripts/slurm_eval.sbatch
#   tail -f logs/aka-eval-<jobid>.out
#
# Override partition/time on the command line, e.g.:
#   sbatch --partition=test --time=01:00:00 scripts/slurm_eval.sbatch

#SBATCH --job-name=aka-eval
#SBATCH --partition=mtech
#SBATCH --gres=gpu:2
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=02:00:00
#SBATCH --output=logs/%x-%j.out

set -euo pipefail

REPO_DIR="${SLURM_SUBMIT_DIR:-$(pwd)}"
cd "$REPO_DIR"
mkdir -p logs

APP_PYTHON="${APP_PYTHON:-/csehome/m25csa007/miniconda3/envs/myenv/bin/python}"
# Unique port per job so concurrent jobs on the same node don't collide
export VLLM_PORT="${VLLM_PORT:-$((8100 + ${SLURM_JOB_ID:-0} % 800))}"
export VLLM_HOST=127.0.0.1
export VLLM_BASE_URL="http://127.0.0.1:${VLLM_PORT}/v1"
# Models and the vLLM env live on /scratch (home quota is too small for them).
export HF_HOME="${HF_HOME:-/scratch/m25csa007/huggingface}"
export VLLM_PYTHON="${VLLM_PYTHON:-/scratch/m25csa007/envs/vllm-serve/bin/python}"
export HF_HUB_OFFLINE=1        # models are pre-cached in $HF_HOME
export TRANSFORMERS_OFFLINE=1
MODEL="${LLM_MODEL:-Qwen/Qwen2.5-7B-Instruct}"
STARTUP_TIMEOUT_S="${STARTUP_TIMEOUT_S:-900}"

echo "Job ${SLURM_JOB_ID:-local} on $(hostname) | GPU(s): ${CUDA_VISIBLE_DEVICES:-unset}"
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || true

VLLM_LOG="logs/vllm-${SLURM_JOB_ID:-local}.log"
# GPU 0 is for vLLM alone; the embedder and reranker in the eval process use GPU 1.
# (On one 24 GB GPU, 7B vLLM leaves no room for the reranker, which then silently drops out.)
CUDA_VISIBLE_DEVICES=0 VLLM_GPU_UTIL="${VLLM_GPU_UTIL:-0.85}" bash scripts/serve_llm.sh > "$VLLM_LOG" 2>&1 &
VLLM_PID=$!
trap 'echo "Stopping vLLM (pid $VLLM_PID)"; kill "$VLLM_PID" 2>/dev/null || true; wait "$VLLM_PID" 2>/dev/null || true' EXIT

echo "Waiting for vLLM on port ${VLLM_PORT} (log: ${VLLM_LOG}) ..."
for ((elapsed = 0; elapsed < STARTUP_TIMEOUT_S; elapsed += 10)); do
    if ! kill -0 "$VLLM_PID" 2>/dev/null; then
        echo "vLLM exited during startup. Last log lines:"; tail -n 40 "$VLLM_LOG"; exit 1
    fi
    if curl -sf "${VLLM_BASE_URL}/models" | grep -q "\"${MODEL}\""; then
        echo "vLLM ready after ${elapsed}s"; break
    fi
    sleep 10
done
if ! curl -sf "${VLLM_BASE_URL}/models" | grep -q "\"${MODEL}\""; then
    echo "vLLM not ready after ${STARTUP_TIMEOUT_S}s. Last log lines:"; tail -n 40 "$VLLM_LOG"; exit 1
fi

# Each dataset has its own questions and report
for dataset in ${EVAL_DATASETS:-synthetic gitlab}; do
    CUDA_VISIBLE_DEVICES=1 "$APP_PYTHON" eval/run_eval.py --dataset "$dataset" "$@"
done
