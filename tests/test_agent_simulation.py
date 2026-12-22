"""Unittest suite for the 100-iteration multi-agent synthetic simulation harness."""

import json
import os
import unittest

from engine.agent_bench import (
    SCENARIOS,
    compare_backends,
    compare_outputs,
    run_suite,
)
from engine.native_stats import library_path


def _native_built() -> bool:
    try:
        return library_path().exists()
    except Exception:
        return False


class TestAgentSimulation(unittest.TestCase):
    def test_python_100_runs_zero_failures(self):
        report = run_suite(runs=100, paths=500, backend="python", seed=42)
        self.assertEqual(report["failed"], 0, report["failures"])
        self.assertEqual(report["passed"], 100 * len(SCENARIOS))
        self.assertEqual(report["total_cases"], 100 * len(SCENARIOS))
        # Ensure outputs are JSON-serializable without NaN/Inf
        json.dumps(report, allow_nan=False)

    def test_deterministic_replay(self):
        a = run_suite(runs=5, paths=500, backend="python", seed=123)
        b = run_suite(runs=5, paths=500, backend="python", seed=123)
        self.assertEqual(a["sample_outputs"], b["sample_outputs"])

    def test_safety_invariants(self):
        report = run_suite(runs=1, paths=500, backend="python", seed=7)
        out = report["sample_outputs"]
        self.assertIn("Critical risk", out["critical_veto"]["veto_label"])
        self.assertTrue(out["protected_sale_block"]["protected_sale_blocked"])
        self.assertEqual(out["stale_data_wait"]["label"], "WAIT FOR DATA")
        self.assertEqual(out["stale_data_wait"]["excluded_count"], 1)
        self.assertTrue(out["technical_20bar_range"]["short_unavailable"])
        self.assertEqual(out["peer_valuation_check"]["excluded"], 2)

    @unittest.skipUnless(_native_built(), "Native Rust library not built")
    def test_rust_100_runs_and_parity(self):
        report = compare_backends(runs=100, paths=500, seed=42, tol=1e-4)
        py = report["python"]
        rs = report["rust"]
        self.assertIsNotNone(rs)
        self.assertEqual(py["failed"], 0, py["failures"])
        self.assertEqual(rs["failed"], 0, rs["failures"])
        self.assertEqual(rs["passed"], 100 * len(SCENARIOS))
        self.assertTrue(report["parity"]["all_ok"], report["parity"])
        json.dumps(report, allow_nan=False)

    def test_compare_outputs_detects_mismatch(self):
        py_out = {"s1": {"value": 100.0, "label": "OK"}}
        rs_out = {"s1": {"value": 101.0, "label": "OK"}}
        res = compare_outputs(py_out, rs_out, tol=1e-4)
        self.assertFalse(res["all_ok"])
        self.assertEqual(res["scenarios"]["s1"]["status"], "fail")

    def test_agents_compare_3d_html_no_static_artifacts(self):
        import tempfile
        from pathlib import Path
        from engine.agent_bench import export_3d_html
        from engine.visuals import agents_compare

        report = compare_backends(runs=2, paths=200, seed=42, tol=1e-4)
        payload = agents_compare(report, fmt="html", synthetic=True)
        self.assertEqual(payload["kind"], "agents")
        self.assertEqual(payload["format"], "html")
        self.assertTrue(payload["interactive_3d"])
        self.assertIn('id="atlas-3d-data"', payload["html"])
        self.assertNotIn("http://", payload["html"])
        self.assertNotIn("https://", payload["html"])
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "agents_compare.html"
            export_3d_html(report, str(out_path))
            self.assertTrue(out_path.exists())
            self.assertEqual(list(Path(tmp).rglob("*.png")), [])
            self.assertEqual(list(Path(tmp).rglob("*.pdf")), [])
            with self.assertRaises(ValueError):
                export_3d_html(report, str(Path(tmp) / "bad.png"))
            with self.assertRaises(ValueError):
                export_3d_html(report, str(Path(tmp) / "bad.pdf"))


if __name__ == "__main__":
    unittest.main()
