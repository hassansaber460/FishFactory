#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="/home/hassan/PycharmProjects/FishFactory"
VENV_BIN="/home/hassan/.local/share/virtualenvs/FishFactory-FiqFCCYh/bin"
STAMP=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR="$PROJECT_DIR/backups"

mkdir -p "$BACKUP_DIR"

"$VENV_BIN/python" -c "
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
dst.close()
src.close()
" "$PROJECT_DIR/db.sqlite3" "$BACKUP_DIR/db_${STAMP}.sqlite3"

echo "SQLite backup written: $BACKUP_DIR/db_${STAMP}.sqlite3"

if [ -d "$PROJECT_DIR/media" ] && [ -n "$(ls -A "$PROJECT_DIR/media" 2>/dev/null)" ]; then
    tar -czf "$BACKUP_DIR/media_${STAMP}.tar.gz" -C "$PROJECT_DIR" media
    echo "Media backup written : $BACKUP_DIR/media_${STAMP}.tar.gz"
fi
