#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/hassan/PycharmProjects/FishFactory"
VENV_BIN="/home/hassan/.local/share/virtualenvs/FishFactory-FiqFCCYh/bin"
CLOUDFLARED_BIN="/home/hassan/.local/bin/cloudflared"
PORT="${FISHFACTORY_PORT:-8001}"

cd "$PROJECT_DIR"
mkdir -p logs/pids media backups

if [ ! -f .env ]; then
    echo "ERROR: .env file not found in $PROJECT_DIR" >&2
    exit 1
fi

spawn_daemon() {
    local log_file="$1"
    local pid_file="$2"
    shift 2
    "$VENV_BIN/python" -c '
import os, sys
log_file, pid_file, *cmd = sys.argv[1:]
pid = os.fork()
if pid > 0:
    sys.exit(0)
os.setsid()
pid2 = os.fork()
if pid2 > 0:
    sys.exit(0)
devnull = os.open(os.devnull, os.O_RDONLY)
os.dup2(devnull, 0)
os.close(devnull)
log_fd = os.open(log_file, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
os.dup2(log_fd, 1)
os.dup2(log_fd, 2)
os.close(log_fd)
with open(pid_file, "w", encoding="utf-8") as f:
    f.write(str(os.getpid()))
os.execvp(cmd[0], cmd)
' "$log_file" "$pid_file" "$@"
}

# Stop existing managed processes if still running
"$PROJECT_DIR/deploy/stop_public_tunnel.sh" >/dev/null 2>&1 || true

# Verify local port is available
if ss -tln | grep -qE "[:.]${PORT}\b"; then
    echo "ERROR: Port ${PORT} is already in use." >&2
    exit 1
fi

echo "Collecting static files..."
"$VENV_BIN/python" manage.py collectstatic --noinput >/dev/null

echo "Starting Gunicorn on 127.0.0.1:${PORT}..."
"$VENV_BIN/gunicorn" FishFactory.wsgi:application \
    --bind "127.0.0.1:${PORT}" \
    --workers 3 \
    --timeout 60 \
    --access-logfile "$PROJECT_DIR/logs/gunicorn_access.log" \
    --error-logfile "$PROJECT_DIR/logs/gunicorn_error.log" \
    --pid "$PROJECT_DIR/logs/pids/gunicorn.pid" \
    --daemon

for _ in $(seq 1 20); do
    if curl -fsS "http://127.0.0.1:${PORT}/healthz/" >/dev/null 2>&1; then
        break
    fi
    sleep 0.5
done

if ! curl -fsS "http://127.0.0.1:${PORT}/healthz/" >/dev/null 2>&1; then
    echo "ERROR: Gunicorn failed local /healthz/ check. Inspect logs/gunicorn_error.log." >&2
    "$PROJECT_DIR/deploy/stop_public_tunnel.sh" >/dev/null 2>&1 || true
    exit 1
fi

echo "Starting exchange-rate scheduler..."
spawn_daemon "$PROJECT_DIR/logs/scheduler.log" "$PROJECT_DIR/logs/pids/scheduler.pid" \
    "$VENV_BIN/python" manage.py run_exchange_rate_scheduler

echo "Starting Cloudflare Quick Tunnel -> http://127.0.0.1:${PORT}..."
: > "$PROJECT_DIR/logs/cloudflared.log"
spawn_daemon "$PROJECT_DIR/logs/cloudflared.log" "$PROJECT_DIR/logs/pids/cloudflared.pid" \
    "$CLOUDFLARED_BIN" tunnel --no-autoupdate --protocol http2 --url "http://127.0.0.1:${PORT}"

PUBLIC_URL=""
for _ in $(seq 1 40); do
    PUBLIC_URL=$(grep -oE 'https://[a-zA-Z0-9-]+\.trycloudflare\.com' "$PROJECT_DIR/logs/cloudflared.log" | head -n 1 || true)
    if [ -n "$PUBLIC_URL" ] && grep -q "Registered tunnel connection" "$PROJECT_DIR/logs/cloudflared.log"; then
        break
    fi
    sleep 0.5
done

if [ -z "$PUBLIC_URL" ]; then
    echo "ERROR: Could not obtain Cloudflare Quick Tunnel URL. Inspect logs/cloudflared.log." >&2
    exit 1
fi

echo "$PUBLIC_URL" > "$PROJECT_DIR/logs/public_url.txt"

# Give edge DNS/routing up to a few seconds to propagate and verify /healthz/
for _ in $(seq 1 15); do
    if curl -fsS --max-time 5 "${PUBLIC_URL}/healthz/" >/dev/null 2>&1; then
        break
    fi
    sleep 1
done

echo "Local URL : http://127.0.0.1:${PORT}"
echo "Public URL: ${PUBLIC_URL}"
