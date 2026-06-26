# Runbook — live services on the A40

Pod: `ssh root@<POD_HOST> -p <SSH_PORT> -i ~/.ssh/id_ed25519`
Code: `/workspace/cancel-sort/`   Data: `/workspace/cancel-sort-data/`   DB: `/workspace/cancel-sort-data/findings.db`

## Critical version pins (CUDA 12.8 driver on this pod)
The default `pip install vllm` pulls torch+cu130 which the 12.8 driver rejects. Required:
- `vllm==0.8.5`  (ships torch 2.6.0+cu124 → works with driver 12.8)
- `transformers==4.51.3`  (newer transformers breaks Qwen2Tokenizer in vllm 0.8.5)
Do NOT `pip install -U vllm/transformers` without re-checking the driver.

## vLLM (LLM endpoint, port 8000)
`/workspace/start_vllm.sh`:
```
export HF_HOME=/workspace/huggingface
vllm serve Qwen/Qwen2.5-7B-Instruct --port 8000 --gpu-memory-utilization 0.90 \
  --max-model-len 16384 --enable-auto-tool-choice --tool-call-parser hermes
```
Launch: `nohup /workspace/start_vllm.sh > /workspace/vllm.log 2>&1 &`
Health: `curl -s localhost:8000/v1/models`

## API server (port 8011 — :8001 is the pod's nginx)
```
cd /workspace/cancel-sort
export DATA_ROOT=/workspace/cancel-sort-data LLM_BASE_URL=http://localhost:8000/v1 \
       DB_PATH=/workspace/cancel-sort-data/findings.db
nohup uvicorn server:app --host 0.0.0.0 --port 8011 > /workspace/api.log 2>&1 &
```
Endpoints: `/health` `/tools` `/corpus` `/corpus/{n}` `/dashboard/{stats,aggregate,crosstab,findings,themes}`
`/pipeline/run-chunk` (POST {chunk,limit}) `/pipeline/status` `/ws/chat` (WebSocket)

## Run a chunk (fills the dashboard)
`curl -s -X POST localhost:8011/pipeline/run-chunk -H 'content-type: application/json' -d '{"chunk":0}'`
then poll `curl -s localhost:8011/pipeline/status`. ~140s for 50 docs (first call warms vLLM).

## Restarting a process
Kill by PID (find via `ps aux | grep "[u]vicorn"` / `ps aux | grep "[Q]wen"`).
NEVER `pkill -f "vllm serve"` / `pkill -f "server:app"` — the pattern matches your own SSH command and self-kills.

## Not yet done
- Port 8011 is pod-local; expose publicly (Cloudflare Tunnel or RunPod proxy) for geohamilton.com to reach it.
- /lab portal UI (Agentic Ops Console) in the resume-site repo.
