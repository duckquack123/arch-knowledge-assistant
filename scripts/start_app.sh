#!/usr/bin/env bash
# Start the web app on this machine, with its LLM in a Slurm GPU job. Ctrl+C stops both.
#
# Usage (from the repo root):  bash scripts/start_app.sh
# Settings: APP_PORT (8501), and any sbatch option, e.g.  bash scripts/start_app.sh --time=08:00:00
set -euo pipefail
cd "$(dirname "$0")/.."

APP_PORT="${APP_PORT:-8501}"
APP_PYTHON="${APP_PYTHON:-/csehome/m25csa007/miniconda3/envs/myenv/bin/python}"
MODEL="${LLM_MODEL:-Qwen/Qwen2.5-7B-Instruct}"

if (exec 3<>"/dev/tcp/127.0.0.1/$APP_PORT") 2>/dev/null; then
    echo "Port $APP_PORT is already in use. Choose another: APP_PORT=8502 bash scripts/start_app.sh"; exit 1
fi

mkdir -p logs .run
chmod 700 .run
(umask 077; od -An -N24 -tx1 /dev/urandom | tr -d ' \n' > .run/llm_key)
VLLM_API_KEY="$(cat .run/llm_key)"
export VLLM_API_KEY

JOB="$(sbatch --parsable "$@" scripts/slurm_llm.sbatch)"
trap 'echo "Stopping the LLM job $JOB"; scancel "$JOB"' EXIT
trap 'exit 130' INT TERM HUP
LOG="logs/aka-llm-$JOB.out"

echo "LLM job $JOB submitted; waiting for a GPU ..."
while [ "$(squeue -h -j "$JOB" -o %T 2>/dev/null)" = "PENDING" ]; do sleep 5; done
NODE="$(squeue -h -j "$JOB" -o %N)"
[ -n "$NODE" ] || { echo "The LLM job ended early. See $LOG"; exit 1; }
export VLLM_BASE_URL="http://$NODE:$((8100 + JOB % 800))/v1"
export NO_PROXY="${NO_PROXY:+$NO_PROXY,}$NODE" no_proxy="${no_proxy:+$no_proxy,}$NODE"

echo "Running on $NODE; loading the model (a few minutes) ..."
# The key goes through stdin so that it does not show up in the process list
until curl -sf -m 5 -K - "$VLLM_BASE_URL/models" <<< "header = \"Authorization: Bearer $VLLM_API_KEY\"" | grep -q "\"$MODEL\""; do
    [ -n "$(squeue -h -j "$JOB" 2>/dev/null)" ] || { echo "The LLM job ended early. Last log lines:"; tail -n 20 "$LOG"; exit 1; }
    sleep 5
done

# This machine has no GPU: the search models run on the CPU
export DEVICE=cpu OMP_NUM_THREADS="${OMP_NUM_THREADS:-4}"
export HF_HOME="${HF_HOME:-/scratch/m25csa007/huggingface}" HF_HUB_OFFLINE=1
echo "Ready: http://localhost:$APP_PORT"
"$APP_PYTHON" -m streamlit run app/streamlit_app.py \
    --server.address 127.0.0.1 --server.port "$APP_PORT" --server.headless true
