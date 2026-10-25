#!/bin/zsh
set -e
PROJECT_DIR="${0:A:h}"
SIM_DIR="${WEB_SIM_DIR:-$PROJECT_DIR/../web-sim}"
PYTHON_BIN="${AEROMANCER_PYTHON:-$PROJECT_DIR/.venv/bin/python}"
NODE_BIN="${AEROMANCER_NODE:-node}"

if [[ ! -x "$PYTHON_BIN" ]]; then
  print -u2 "Создайте .venv и установите зависимости по инструкции README.md"
  exit 1
fi

if ! curl -fsS http://127.0.0.1:3003/ >/dev/null 2>&1; then
  if [[ ! -f "$SIM_DIR/node_modules/vite/bin/vite.js" ]]; then
    print -u2 "Укажите WEB_SIM_DIR — путь к установленному web-sim с зависимостями"
    exit 1
  fi
  (cd "$SIM_DIR" && "$NODE_BIN" node_modules/vite/bin/vite.js --host 127.0.0.1) &
  SIM_PROCESS=$!
  trap 'kill "$SIM_PROCESS" 2>/dev/null || true' EXIT
  for attempt in {1..30}; do
    curl -fsS http://127.0.0.1:3003/ >/dev/null 2>&1 && break
    sleep 1
  done
  if ! curl -fsS http://127.0.0.1:3003/ >/dev/null 2>&1; then
    print -u2 "Web-sim не запустился на порту 3003"
    exit 1
  fi
fi

cd "$PROJECT_DIR"
"$PYTHON_BIN" server.py
