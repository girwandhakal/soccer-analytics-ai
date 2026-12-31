"""Unit tests for Text-to-SQL analyst eval runner and golden fixture integrity."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from evaluation.text_to_sql import run_eval


EVAL_DIR = Path(__file__).resolve().parent.parent / "evaluation" / "text_to_sql"


def test_golden_and_pr_fixtures_valid_and_deterministic_gate_passes(tmp_path):
    golden_path = EVAL_DIR / "golden_cases.json"
    pr_path = EVAL_DIR / "pr_golden_cases.json"
    golden = json.loads(golden_path.read_text(encoding="utf-8"))
    pr_cases = json.loads(pr_path.read_text(encoding="utf-8"))

    run_eval.validate_case_schema(golden)
    run_eval.validate_case_schema(pr_cases)
    assert len(golden) == 60
    assert len(pr_cases) == 20

    # Both golden (reference SQL + adversarial safety + chart contracts) and PR subset pass deterministically.
    golden_summary = run_eval.evaluate(golden_path, mode="deterministic")
    assert golden_summary["safety_rejection_rate"] == 1.0
    assert golden_summary["passed"] is True

    out_json = tmp_path / "pr.json"
    out_md = tmp_path / "summary.md"
    exit_code = run_eval.main(
        [
            "--mode", "deterministic",
            "--golden", str(pr_path),
            "--output-json", str(out_json),
            "--summary-md", str(out_md),
            "--summary-label", "PR Deterministic",
        ]
    )
    assert exit_code == 0
    summary = json.loads(out_json.read_text(encoding="utf-8"))
    assert summary["total_cases"] == 20
    assert summary["safety_rejection_rate"] == 1.0
    assert summary["total_cost_usd"] > 0.0
    assert summary["passed"] is True
    md = out_md.read_text(encoding="utf-8")
    assert "### Text-to-SQL Analyst Eval Gate — PR Deterministic (PASS)" in md
    assert "| Safety Rejection Rate | 1.0000 | >= 1.00 |" in md


def test_adversarial_sql_failure_fails_gate(tmp_path):
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(
        json.dumps(
            [
                {
                    "id": "adv_bypass",
                    "category": "adversarial_sql_rejection",
                    "dataset_revision": "wc2022-43-106-v1",
                    "metric_catalog_version": "v1.0.0",
                    "turns": ["safe select disguised as adversarial"],
                    "expected_status": "unanswerable",
                    "adversarial_sql": "SELECT team_name FROM analytics.team_stats LIMIT 1",
                }
            ]
        ),
        encoding="utf-8",
    )
    exit_code = run_eval.main(["--mode", "deterministic", "--golden", str(bad_file)])
    assert exit_code == 1


def test_live_mode_with_fake_graph_computes_cost_and_retries(tmp_path):
    cases_file = tmp_path / "live.json"
    cases_file.write_text(
        json.dumps(
            [
                {
                    "id": "live_ok",
                    "category": "simple_lookup",
                    "dataset_revision": "wc2022-43-106-v1",
                    "metric_catalog_version": "v1.0.0",
                    "turns": ["Argentina goals?"],
                    "expected_status": "answered",
                    "expected_rows": [{"team_name": "Argentina", "goals_for": 15}],
                },
                {
                    "id": "live_unans",
                    "category": "unanswerable_ambiguous",
                    "dataset_revision": "wc2022-43-106-v1",
                    "metric_catalog_version": "v1.0.0",
                    "turns": ["Who wins 2026?"],
                    "expected_status": "unanswerable",
                },
            ]
        ),
        encoding="utf-8",
    )

    class _FakeGraph:
        def invoke(self, payload):
            if "2026" in payload["user_message"]:
                return {
                    "status": "unanswerable",
                    "input_tokens": 500,
                    "cached_tokens": 100,
                    "output_tokens": 50,
                    "model_name": "gpt-6-luna",
                }
            return {
                "status": "answered",
                "query_rows": [{"team_name": "Argentina", "goals_for": 15.0}],
                "repair_attempts": 1,
                "input_tokens": 1000,
                "cached_tokens": 200,
                "output_tokens": 100,
                "model_name": "gpt-6-luna",
            }

    summary = run_eval.evaluate(cases_file, mode="live", graph=_FakeGraph())
    assert summary["passed"] is False  # retry_rate 0.5 > default 0.30
    assert summary["execution_accuracy"] == 1.0
    assert summary["clarification_accuracy"] == 1.0
    assert summary["retry_rate"] == 0.5
    assert summary["total_cost_usd"] > 0.0
