---
trigger: always_on
---

# Auto-Commit & Push Chart Changes

Whenever you complete and verify a change to chart code, templates, or chart tests (`engine/visuals_2d.html`, `engine/visuals.py`, `engine/chart.html`, `engine/chart.py`, `engine/candles.py`, chart logic in `engine/reporting.py`, and `tests/test_visuals.py` / `tests/test_chart.py` / `tests/test_candles.py`):

1. Stage **only** the relevant chart source/test files (never private data, local exports, credentials, or untracked scratch files).
2. Run relevant chart tests and confirm they pass.
3. Automatically `git commit` with a clear, concise message and `git push` to the tracked remote branch on GitHub (`origin`) **without asking for confirmation first**.
4. Report the pushed commit SHA and branch concisely in your final reply. If push fails (e.g., auth or conflict), report the error clearly instead of force-pushing.
