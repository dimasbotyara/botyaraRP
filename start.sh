#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    CYAN='\033[96m'
    GREEN='\033[92m'
    RED='\033[91m'
    RESET='\033[0m'
else
    CYAN=''
    GREEN=''
    RED=''
    RESET=''
fi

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
    if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
        say "$RED" "Python 3.12 or newer is required."
        exit 1
    fi
    say "$CYAN" "Creating virtual environment..."
    "$PYTHON" -m venv .venv
    PYTHON=.venv/bin/python
fi

if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 12))'; then
    say "$RED" "Python 3.12 or newer is required."
    exit 1
fi

if ! "$PYTHON" tools/dependencies_ready.py; then
    say "$CYAN" "Installing missing Python dependencies..."
    "$PYTHON" -m pip install --disable-pip-version-check --quiet -r requirements.txt
    if ! "$PYTHON" tools/dependencies_ready.py; then
        say "$RED" "Some required Python packages are still missing."
        exit 1
    fi
fi
say "$GREEN" "Starting botyaraRP..."
exec "$PYTHON" serve.py
