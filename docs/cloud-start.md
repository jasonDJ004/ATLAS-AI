Use the existing isolated checkout in /workspace/ATLAS-AI. Do not create a Git worktree unless explicitly requested. From that directory run

```bash
export CARGO_HOME=/workspace/.atlas-cargo RUSTUP_HOME=/workspace/.atlas-rustup
export PATH="$CARGO_HOME/bin:$PATH"
source .venv/bin/activate
export ATLAS_RUST=1 MPLCONFIGDIR=/workspace/.atlas-mpl
cargo test --manifest-path native/Cargo.toml --offline --locked
python -m engine.build_native
python -m pytest -q
python -m engine.demo
python -m engine.market_data status
```

Check that both suites run and the demo prints synthetic INR scenarios. Rebuild after native changes. For historical data, inspect docs/market-data.md. Do not bundle credentials or redistribute downloaded records in a public environment. No server is needed for unit tests.
