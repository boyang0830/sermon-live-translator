#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

find_uv() {
  for bin in "$(command -v uv 2>/dev/null || true)" "${HOME}/.local/bin/uv" "${HOME}/.cargo/bin/uv" "/opt/homebrew/bin/uv" "/usr/local/bin/uv"; do
    if [ -n "$bin" ] && [ -x "$bin" ]; then
      echo "$bin"
      return 0
    fi
  done
  return 1
}

if [ ! -x ".venv/bin/python" ]; then
  echo "Creating Python virtual environment..."
  UV_BIN="$(find_uv || true)"
  if [ -n "$UV_BIN" ]; then
    "$UV_BIN" venv --python 3.12 .venv
    "$UV_BIN" pip install --python .venv/bin/python -r requirements.txt
  else
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install -r requirements.txt
  fi
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "Created .env from .env.example. You can edit .env or enter your API keys in the web UI."
fi

load_env() {
  if [ -f ".env" ]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
  fi
}

load_env

HOST="${HOST:-0.0.0.0}"
PORT="${PORT:-8765}"
LAN_IP=$(.venv/bin/python -c '
import socket
ip = "127.0.0.1"
for target in (("10.255.255.255", 1), ("8.8.8.8", 80)):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(target)
        ip = s.getsockname()[0]
        s.close()
        break
    except Exception:
        pass
print(ip)
' 2>/dev/null || echo "127.0.0.1")

echo "================================================================"
echo "  Sermon Live Translator (Mode 1 Soundbooth + Mode 2 Broadcast)"
echo "  音控台控制台 (本机):   http://127.0.0.1:${PORT}"
echo "  会众手机收听 (局域网): http://${LAN_IP}:${PORT}/listen"
echo "================================================================"

if [ "${AUTO_OPEN:-0}" = "1" ] && command -v open >/dev/null 2>&1; then
  (
    sleep 2
    if [ -d "/Applications/Google Chrome.app" ]; then
      open -a "Google Chrome" "http://127.0.0.1:${PORT}"
    elif [ -d "/Applications/Microsoft Edge.app" ]; then
      open -a "Microsoft Edge" "http://127.0.0.1:${PORT}"
    else
      open "http://127.0.0.1:${PORT}"
    fi
  ) &
fi

export SERMON_SUPERVISED=1

while true; do
  load_env
  HOST="${HOST:-0.0.0.0}"
  PORT="${PORT:-8765}"
  set +e
  .venv/bin/uvicorn server:app --host "${HOST}" --port "${PORT}"
  rc=$?
  set -e
  if [ "$rc" -eq 42 ]; then
    echo ""
    echo "[Sermon Live Translator] Update applied — restarting server automatically..."
    echo ""
    sleep 1
    continue
  fi
  exit "$rc"
done
