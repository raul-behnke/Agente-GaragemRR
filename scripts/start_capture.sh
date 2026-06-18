#!/usr/bin/env bash
# Sobe FastAPI (venv) + ngrok e mostra a URL pública.
set -euo pipefail

cd "$(dirname "$0")/.."

PORT="${APP_PORT:-8000}"
LOG_DIR="./data/logs"
mkdir -p "$LOG_DIR"

pkill -f "uvicorn app.main:app" 2>/dev/null || true
pkill -f "ngrok http" 2>/dev/null || true
sleep 1

echo "[start] uvicorn na porta $PORT (venv)..."
nohup .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "$PORT" \
  > "$LOG_DIR/uvicorn.log" 2>&1 &
UVICORN_PID=$!
echo "[start] uvicorn pid=$UVICORN_PID"

for i in {1..20}; do
  if curl -sf "http://127.0.0.1:$PORT/healthz" > /dev/null; then
    echo "[start] healthz OK"
    break
  fi
  sleep 0.5
done

echo "[start] ngrok..."
nohup ngrok http "$PORT" --log=stdout > "$LOG_DIR/ngrok.log" 2>&1 &
NGROK_PID=$!

PUBLIC_URL=""
for i in {1..30}; do
  sleep 0.5
  PUBLIC_URL=$(curl -sf http://127.0.0.1:4040/api/tunnels 2>/dev/null \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(next((t['public_url'] for t in d.get('tunnels',[]) if t.get('proto')=='https'), ''))" 2>/dev/null || echo "")
  [[ -n "$PUBLIC_URL" ]] && break
done

echo
echo "=================================================="
if [[ -n "$PUBLIC_URL" ]]; then
  echo " URL pública (use no GHL):  $PUBLIC_URL"
  echo " Inbound webhook:            $PUBLIC_URL/webhook/inbound"
  echo " Captura genérica (debug):   $PUBLIC_URL/webhook/capture/<qualquer>"
  echo " Healthcheck:                $PUBLIC_URL/healthz"
  echo " Dumps:                      $PUBLIC_URL/dumps"
  echo " Painel ngrok:               http://127.0.0.1:4040"
else
  echo " ⚠️  Não consegui extrair URL ngrok. Abra http://127.0.0.1:4040 manualmente."
fi
echo "=================================================="
echo " tail -f $LOG_DIR/uvicorn.log"
echo " ./scripts/stop_capture.sh   para parar"
