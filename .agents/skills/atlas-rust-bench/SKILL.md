---
name: atlas-rust-bench
description: Build the zero-dependency Rust atlas_stats crate, run Rust and Python test suites, and execute the deterministic 100x multi-agent parity and latency benchmark with a live 2D HTML comparison view. Use when modifying native/src/*.rs, engine/native_stats.py, or running performance benchmarks.
---

# ATLAS Rust Build & 100× Benchmark

## Hard Constraints
- `native/Cargo.toml` must stay **zero-dependency**.
- `native/src/*.rs` must contain **zero** `std::fs`, `std::net`, `std::process`, or `std::env` calls.
- Always build locally from trusted source; never download prebuilt binaries.

## One-Shot Verify Pipeline
Run from `/home/antigravity/jasonDJ004/ATLAS-AI`:

```bash
# 1. Build local release shared library
.venv/bin/python -m engine.build_native

# 2. Rust unit tests (offline, locked)
cargo test --manifest-path native/Cargo.toml --offline --locked

# 3. Full Python test suite with Rust backend active
ATLAS_RUST=1 .venv/bin/python -m pytest -q

# 4. Deterministic 100× multi-agent benchmark (Python vs ATLAS_RUST=1, parity + latency)
.venv/bin/python -m engine.agent_bench --runs 100 --paths 2000
```

## Static Guard Check
```bash
rg -n "std::(fs|net|process|env)" native/src/ || echo "Rust sandbox clean"
rg -n "matplotlib|savefig|visuals_3d|interactive_3d" engine/ || echo "Live 2D HTML clean"
```

## Visual Output
Render benchmark parity/latency via `engine.visuals.agents_compare(report, fmt="html")` or `engine.agent_bench.export_2d_html(report, path)` (live 2D HTML only, never PNG/JPG/SVG/PDF).
