#!/usr/bin/env bash
# Mata uvicorn e ngrok iniciados pelo start_capture.sh
set -euo pipefail
pkill -f "uvicorn app.main:app" 2>/dev/null && echo "[stop] uvicorn morto" || echo "[stop] uvicorn não estava rodando"
pkill -f "ngrok http" 2>/dev/null && echo "[stop] ngrok morto" || echo "[stop] ngrok não estava rodando"
