#!/usr/bin/env bash
# Run from a private checkout with Python 3.11+ and stable Cargo installed.
set -euo pipefail
cd "$(dirname "$0")"
if ! command -v cargo >/dev/null; then
    echo "Install stable Rust and Cargo before continuing." >&2
    exit 1
fi
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -r requirements-mcp.txt
python -m engine.build_native
python -m engine.market_data init
if [[ $# -gt 0 ]]; then
    python -m engine.market_data sync "$@"
fi
