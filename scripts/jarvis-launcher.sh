#!/bin/bash
# JARVIS — AI-OS Desktop Interface Launcher
# macOS .app bundle wrapper script
#
# Install:
#   Place this script at: JARVIS.app/Contents/MacOS/JARVIS
#   Make executable: chmod +x JARVIS.app/Contents/MacOS/JARVIS
#
# Or create the bundle directly:
#   python3 -m aios.jarvis.desktop
#   python3 -m aios.jarvis.server --setup-desktop

set -euo pipefail

# ── Configuration ─────────────────────────────────────────────────
PORT="${JARVIS_PORT:-8765}"
OPEN_BROWSER="${JARVIS_OPEN_BROWSER:-true}"
LOG_DIR="${HOME}/Library/Logs/JARVIS"
PID_FILE="${TMPDIR:-/tmp}/jarvis.pid"
APP_NAME="JARVIS"

# ── Colors for terminal output ────────────────────────────────────
CYAN='\033[0;36m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m'

# ── Utility functions ─────────────────────────────────────────────
log_info() { echo -e "${CYAN}[JARVIS]${NC} $1"; }
log_ok()   { echo -e "${GREEN}[JARVIS]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[JARVIS]${NC} $1"; }
log_err()  { echo -e "${RED}[JARVIS]${NC} $1" >&2; }

cleanup() {
    if [ -f "$PID_FILE" ]; then
        local old_pid
        old_pid=$(cat "$PID_FILE" 2>/dev/null || echo "")
        if [ -n "$old_pid" ] && kill -0 "$old_pid" 2>/dev/null; then
            log_info "Stopping JARVIS (PID: $old_pid)..."
            kill "$old_pid" 2>/dev/null || true
            sleep 1
        fi
        rm -f "$PID_FILE"
    fi
}

# ── Resolve project root ──────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Walk up from script location to find the project root
PROJECT_DIR="$SCRIPT_DIR"
for _ in $(seq 1 10); do
    if [ -f "$PROJECT_DIR/pyproject.toml" ]; then
        break
    fi
    PROJECT_DIR="$(dirname "$PROJECT_DIR")"
done

if [ ! -f "$PROJECT_DIR/pyproject.toml" ]; then
    log_err "Could not find AI-OS project directory"
    log_err "Expected pyproject.toml in parent directories"
    exit 1
fi

# ── Setup ─────────────────────────────────────────────────────────
mkdir -p "$LOG_DIR"
cd "$PROJECT_DIR"

# ── Check if already running ──────────────────────────────────────
if [ -f "$PID_FILE" ]; then
    _jarvis_pid=$(cat "$PID_FILE" 2>/dev/null || echo "")
    if [ -n "$_jarvis_pid" ] && kill -0 "$_jarvis_pid" 2>/dev/null; then
        log_info "JARVIS already running (PID: $_jarvis_pid)"
        log_info "Opening browser..."
        open "http://127.0.0.1:${PORT}"
        exit 0
    else
        log_warn "Stale PID file found — cleaning up"
        rm -f "$PID_FILE"
    fi
fi

# Also check port
if command -v lsof &>/dev/null; then
    if lsof -i ":$PORT" -P -n 2>/dev/null | grep -q LISTEN; then
        log_info "JARVIS already running on port $PORT"
        log_info "Opening browser..."
        open "http://127.0.0.1:${PORT}"
        exit 0
    fi
fi

# ── Check Python environment ──────────────────────────────────────
if command -v uv &>/dev/null; then
    PYTHON="uv run python3"
elif command -v poetry &>/dev/null; then
    PYTHON="poetry run python3"
else
    PYTHON="python3"
fi

# Verify the JARVIS module is importable
if ! $PYTHON -c "from aios.jarvis.server import start_jarvis" 2>/dev/null; then
    log_warn "JARVIS not installed — installing..."
    if command -v uv &>/dev/null; then
        uv sync
    elif command -v pip3 &>/dev/null; then
        pip3 install -e ".[all]"
    else
        pip3 install -e ".[all]"
    fi
fi

# ── Start JARVIS ──────────────────────────────────────────────────
trap cleanup EXIT INT TERM

BROWSER_FLAG=""
if [ "$OPEN_BROWSER" != "true" ]; then
    BROWSER_FLAG="--no-browser"
fi

JARVIS_LOG="$LOG_DIR/jarvis.log"

log_info "Starting JARVIS — AI-OS Desktop Interface"
log_info "Project root: $PROJECT_DIR"
log_info "Port: $PORT"
log_info "Logs: $JARVIS_LOG"
log_info ""

# Log rotation (keep last 3)
if [ -f "$JARVIS_LOG" ]; then
    mv "$JARVIS_LOG" "$JARVIS_LOG.old" 2>/dev/null || true
    rm -f "$JARVIS_LOG.older" 2>/dev/null || true
    if [ -f "$JARVIS_LOG.old" ]; then
        mv "$JARVIS_LOG.old" "$JARVIS_LOG.older" 2>/dev/null || true
    fi
fi

# Start in background and capture PID
nohup $PYTHON -m aios.jarvis.server $BROWSER_FLAG >> "$JARVIS_LOG" 2>&1 &
JARVIS_PID=$!
echo "$JARVIS_PID" > "$PID_FILE"

log_ok "JARVIS started (PID: $JARVIS_PID)"
log_info "Log: $JARVIS_LOG"
log_info ""

# Wait for server to be ready
for i in $(seq 1 15); do
    if curl -s "http://127.0.0.1:${PORT}/api/status" >/dev/null 2>&1; then
        log_ok "JARVIS ready at http://127.0.0.1:${PORT}"
        if [ "$OPEN_BROWSER" = "true" ]; then
            open "http://127.0.0.1:${PORT}"
        fi
        exit 0
    fi
    sleep 0.5
done

log_warn "JARVIS started but not yet responding on port $PORT"
log_info "Check logs: $JARVIS_LOG"
exit 0
