#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

CYAN='\033[96m'
GREEN='\033[92m'
YELLOW='\033[93m'
RED='\033[91m'
RESET='\033[0m'

say() { printf '%b%s%b\n' "$1" "$2" "$RESET"; }
fail() {
    say "$RED" "Startup failed. Check Python 3.12 and your internet connection for first-time setup."
    exit 1
}
trap fail ERR

if [[ -x .venv/bin/python ]]; then
    PYTHON=.venv/bin/python
else
    PYTHON="$(command -v python3.12 || command -v python3 || true)"
    [[ -n "$PYTHON" ]] || { say "$RED" "Python 3 is required."; exit 1; }
    say "$CYAN" "Creating virtual environment..."
    "$PYTHON" -m venv .venv
    PYTHON=.venv/bin/python
fi

if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    say "$RED" "Python 3.12 or newer is required."
    exit 1
fi

say "$CYAN" "Installing or checking dependencies..."
"$PYTHON" -m pip install -r requirements.txt
say "$GREEN" "Starting BotyaraRP..."
exec "$PYTHON" serve.py
