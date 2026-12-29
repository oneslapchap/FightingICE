#!/bin/bash
set -euo pipefail
export PATH="$PATH:$HOME/.local/bin:$HOME/.grok/bin"
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -s FightingICE7.1/data/characters/ZEN/Motion.csv ]]; then
    echo "Run bash setup.sh first." >&2
    exit 1
fi
if [[ "$(uname -s)" == Darwin ]]; then
    export PATH="$(brew --prefix openjdk@21)/bin:$PATH"
fi
exec .venv/bin/python -u arena.py "$@"
