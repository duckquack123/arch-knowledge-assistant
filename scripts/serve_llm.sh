#!/usr/bin/env bash
# Start vLLM OpenAI-compatible server for Qwen2.5-7B-Instruct
# Optimized for 24 GB VRAM GPU with BGE-M3 and Reranker co-located.

set -euo pipefail

MODEL_NAME="${LLM_MODEL:-Qwen/Qwen2.5-7B-Instruct}"
HOST="${VLLM_HOST:-0.0.0.0}"
PORT="${VLLM_PORT:-8000}"
GPU_UTIL="${VLLM_GPU_UTIL:-0.70}"
MAX_MODEL_LEN="${VLLM_MAX_MODEL_LEN:-8192}"

# Conda environment with vLLM (override with VLLM_PYTHON=/path/to/python)
VLLM_ENV_PYTHON="${VLLM_PYTHON:-/csehome/m25csa007/miniconda3/envs/vllm-env/bin/python}"

# Ignore ~/.local site-packages: a stray user-level vLLM/torch there shadows the env's own
# packages (and a CUDA 13 build cannot load on the cluster's driver 570 / CUDA 12.8).
export PYTHONNOUSERSITE=1

if [ -f "$VLLM_ENV_PYTHON" ]; then
    PYTHON_CMD="$VLLM_ENV_PYTHON"
else
    PYTHON_CMD="python3"
fi

echo "=========================================================="
echo " Starting vLLM Server"
echo " Model:               $MODEL_NAME"
echo " Host:                $HOST"
echo " Port:                $PORT"
echo " GPU Memory Util:     $GPU_UTIL"
echo " Max Model Len:       $MAX_MODEL_LEN"
echo " Python Binary:       $PYTHON_CMD"
echo "=========================================================="

exec "$PYTHON_CMD" -m vllm.entrypoints.openai.api_server \
    --model "$MODEL_NAME" \
    --host "$HOST" \
    --port "$PORT" \
    --gpu-memory-utilization "$GPU_UTIL" \
    --max-model-len "$MAX_MODEL_LEN" \
    --dtype bfloat16 \
    --trust-remote-code \
    --disable-log-requests

