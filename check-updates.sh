#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

GREEN='\033[92m'
RED='\033[91m'
RESET='\033[0m'
PYTHON=.venv/bin/python
if [[ ! -x "$PYTHON" ]]; then
    PYTHON="$(command -v python3.12 || command -v python3 || true)"
fi
if [[ -z "$PYTHON" ]]; then
    printf '%bPython 3 is required. Run ./start.sh after installing Python 3.12.%b\n' "$RED" "$RESET"
    exit 1
fi

if ! "$PYTHON" -c 'import dulwich' >/dev/null 2>&1; then
    printf '%bDulwich is not installed. Run ./start.sh first.%b\n' "$RED" "$RESET"
    exit 1
fi
printf '%b' "$GREEN"
"$PYTHON" -m tools.check_updates
status=$?
printf '%b' "$RESET"
exit "$status"
