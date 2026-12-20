#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/hassan/PycharmProjects/FishFactory"
PID_DIR="$PROJECT_DIR/logs/pids"

stop_pid_file() {
    local name="$1"
    local pid_file="$PID_DIR/${name}.pid"
    if [ -f "$pid_file" ]; then
        local pid
        pid=$(cat "$pid_file" 2>/dev/null || true)
        if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
            kill "$pid" 2>/dev/null || true
            for _ in $(seq 1 15); do
                if ! kill -0 "$pid" 2>/dev/null; then
                    break
                fi
                sleep 0.2
            done
            if kill -0 "$pid" 2>/dev/null; then
                kill -9 "$pid" 2>/dev/null || true
            fi
            echo "Stopped ${name} (PID ${pid})."
        fi
        rm -f "$pid_file"
    fi
}

stop_pid_file "cloudflared"
stop_pid_file "scheduler"
stop_pid_file "gunicorn"
