#!/usr/bin/env bash
# Debian x86-64 Codex Cloud checkout
set -e
cd /workspace/ATLAS-AI
export CARGO_HOME=/workspace/.atlas-cargo RUSTUP_HOME=/workspace/.atlas-rustup
export PATH="$CARGO_HOME/bin:$PATH"
if ! cargo --version >/dev/null 2>&1; then
  base=https://static.rust-lang.org/rustup/dist/x86_64-unknown-linux-gnu
  curl -fsSL "$base/rustup-init" -o /workspace/rustup-init
  hash=$(curl -fsSL "$base/rustup-init.sha256" | cut -d' ' -f1)
  echo "$hash  /workspace/rustup-init" | sha256sum -c -
  chmod +x /workspace/rustup-init
  /workspace/rustup-init -y --no-modify-path --profile minimal --default-toolchain 1.88.0 --component rustfmt
fi
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -q -r requirements-mcp.txt
python -m engine.build_native
python -m engine.market_data init
