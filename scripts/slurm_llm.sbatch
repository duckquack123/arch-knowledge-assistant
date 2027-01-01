#!/usr/bin/env bash
# Serve the LLM on one GPU for the web app. Started by scripts/start_app.sh, which writes the key file.

#SBATCH --job-name=aka-llm
#SBATCH --partition=mtech
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=4
#SBATCH --mem=24G
#SBATCH --time=04:00:00
#SBATCH --output=logs/%x-%j.out

set -euo pipefail
cd "${SLURM_SUBMIT_DIR:-$(pwd)}"

# The app runs on another machine, so the server listens on the cluster network and requires this key.
VLLM_API_KEY="$(cat .run/llm_key)"
export VLLM_API_KEY
export VLLM_HOST=0.0.0.0
export VLLM_PORT=$((8100 + SLURM_JOB_ID % 800))
export VLLM_GPU_UTIL="${VLLM_GPU_UTIL:-0.85}"
export HF_HOME="${HF_HOME:-/scratch/m25csa007/huggingface}"
export VLLM_PYTHON="${VLLM_PYTHON:-/scratch/m25csa007/envs/vllm-serve/bin/python}"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
exec bash scripts/serve_llm.sh
