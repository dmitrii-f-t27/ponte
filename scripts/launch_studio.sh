#!/bin/zsh
# =============================================================================
# Ponte — Automatic Multi-Service Launcher (macOS Desktop App)
# Automatically starts:
#   1. Ollama local LLM daemon (if needed)
#   2. Web UI production build (if web/dist is missing)
#   3. Optional cloudflared / ngrok webhook tunnel (if AUTO_START_TUNNEL=true)
#   4. br-caller FastAPI + Pipecat + Local TTS server on 127.0.0.1:8765
# Then opens http://127.0.0.1:8765 in the default macOS browser.
# =============================================================================

set -u

export PATH="/opt/homebrew/bin:/usr/local/bin:/Users/ssdm4/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

PROJECT_DIR="/Volumes/SSDD/PROGS/br-caller"
LOG_DIR="$PROJECT_DIR/.cache/logs"
SERVER_LOG="$LOG_DIR/server.log"
SERVER_PID_FILE="$LOG_DIR/server.pid"
TUNNEL_LOG="$LOG_DIR/tunnel.log"
TUNNEL_PID_FILE="$LOG_DIR/tunnel.pid"
HOST="127.0.0.1"
PORT="8765"
APP_URL="http://${HOST}:${PORT}"

notify_mac() {
  local title="$1"
  local msg="$2"
  /usr/bin/osascript -e "display notification \"${msg}\" with title \"${title}\"" >/dev/null 2>&1 || true
}

alert_error() {
  local msg="$1"
  /usr/bin/osascript -e "display alert \"Ponte\" message \"${msg}\" as critical" >/dev/null 2>&1 || true
}

# 1. Verify external volume / project path exists
if [[ ! -d "$PROJECT_DIR" ]]; then
  alert_error "Диск /Volumes/SSDD не подключён или папка $PROJECT_DIR не найдена."
  exit 1
fi

mkdir -p "$LOG_DIR"
cd "$PROJECT_DIR" || exit 1

# Read optional PORT / LLM_PROVIDER / AUTO_START_TUNNEL from .env if present
LLM_PROVIDER_CFG="ollama"
AUTO_TUNNEL="false"
if [[ -f "$PROJECT_DIR/.env" ]]; then
  env_port=$(grep -E '^PORT=' "$PROJECT_DIR/.env" | tail -n 1 | cut -d'=' -f2- | tr -d ' "\r')
  [[ -n "$env_port" ]] && PORT="$env_port" && APP_URL="http://${HOST}:${PORT}"
  env_llm=$(grep -E '^LLM_PROVIDER=' "$PROJECT_DIR/.env" | tail -n 1 | cut -d'=' -f2- | tr -d ' "\r' | tr '[:upper:]' '[:lower:]')
  [[ -n "$env_llm" ]] && LLM_PROVIDER_CFG="$env_llm"
  env_tun=$(grep -E '^AUTO_START_TUNNEL=' "$PROJECT_DIR/.env" | tail -n 1 | cut -d'=' -f2- | tr -d ' "\r' | tr '[:upper:]' '[:lower:]')
  [[ -n "$env_tun" ]] && AUTO_TUNNEL="$env_tun"
fi

# 2. Ensure Ollama is running when LLM_PROVIDER=ollama
if [[ "$LLM_PROVIDER_CFG" == "ollama" ]]; then
  if ! /usr/bin/curl -fsS --max-time 1.5 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
    notify_mac "Ponte" "Запускаю локальный LLM-сервер Ollama..."
    if [[ -d "/Applications/Ollama.app" ]]; then
      /usr/bin/open -g -a "/Applications/Ollama.app" >/dev/null 2>&1 || true
    elif command -v ollama >/dev/null 2>&1; then
      /usr/bin/nohup ollama serve </dev/null >>"$LOG_DIR/ollama.log" 2>&1 &
    fi
    for _ in {1..20}; do
      if /usr/bin/curl -fsS --max-time 1.5 "http://127.0.0.1:11434/api/tags" >/dev/null 2>&1; then
        break
      fi
      /bin/sleep 0.6
    done
  fi
fi

# 3. Ensure frontend production bundle exists
if [[ ! -f "$PROJECT_DIR/web/dist/index.html" ]]; then
  if command -v npm >/dev/null 2>&1 && [[ -f "$PROJECT_DIR/web/package.json" ]]; then
    notify_mac "Ponte" "Собираю веб-интерфейс..."
    (cd "$PROJECT_DIR/web" && npm run build >>"$SERVER_LOG" 2>&1) || true
  fi
fi

# 4. Optional webhook tunnel auto-start (for live Twilio calls)
if [[ "$AUTO_TUNNEL" == "true" ]]; then
  if ! pgrep -f "cloudflared tunnel.*${PORT}" >/dev/null 2>&1 && ! pgrep -f "ngrok http.*${PORT}" >/dev/null 2>&1; then
    if command -v cloudflared >/dev/null 2>&1; then
      /usr/bin/nohup cloudflared tunnel --url "http://127.0.0.1:${PORT}" </dev/null >>"$TUNNEL_LOG" 2>&1 &
      echo $! >"$TUNNEL_PID_FILE"
    elif command -v ngrok >/dev/null 2>&1; then
      /usr/bin/nohup ngrok http "${PORT}" </dev/null >>"$TUNNEL_LOG" 2>&1 &
      echo $! >"$TUNNEL_PID_FILE"
    fi
  fi
fi

# 5. Start Ponte FastAPI + TTS + Pipecat server if not already healthy
if /usr/bin/curl -fsS --max-time 1.5 "${APP_URL}/health" >/dev/null 2>&1; then
  if [[ "${1:-}" != "--no-open" ]]; then
    notify_mac "Ponte" "Сервер активен — открываю приложение"
    /usr/bin/open "$APP_URL"
  fi
  exit 0
fi

notify_mac "Ponte" "Запускаю голосовой сервер (Kokoro TTS + Pipecat)..."

export HF_HOME="$PROJECT_DIR/.cache/huggingface"
export HUGGINGFACE_HUB_CACHE="$PROJECT_DIR/.cache/huggingface/hub"

/usr/bin/nohup "$PROJECT_DIR/.venv/bin/br-caller" ui \
  --host "$HOST" \
  --port "$PORT" \
  --no-open \
  </dev/null >>"$SERVER_LOG" 2>&1 &

SERVER_PID=$!
echo "$SERVER_PID" >"$SERVER_PID_FILE"

# Wait up to 30 seconds for /health to answer 200 OK
READY=0
for _ in {1..50}; do
  if /usr/bin/curl -fsS --max-time 1.5 "${APP_URL}/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  if ! kill -0 "$SERVER_PID" >/dev/null 2>&1; then
    break
  fi
  /bin/sleep 0.6
done

if [[ "$READY" -eq 1 ]]; then
  if [[ "${1:-}" != "--no-open" ]]; then
    notify_mac "Ponte" "Готово! Открываю ${APP_URL}"
    /usr/bin/open "$APP_URL"
  fi
  exit 0
else
  alert_error "Сервер не смог запуститься на ${APP_URL}. Проверьте лог: ${SERVER_LOG}"
  exit 1
fi
