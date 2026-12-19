"""Unit checks for tactical retrieval eval runner CLI and golden fixture integrity."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from backend.api.schemas import SequenceFilters
from evaluation.tactical_search import load_pr_fixtures, run_eval


EVAL_DIR = Path(__file__).resolve().parent.parent / "evaluation" / "tactical_search"


def _fake_response(uids: list[str], *, team: str = "Alpha FC", stage: str = "Final", mode: str = "hybrid_vector"):
    rows = [
        {
            "possession_uid": uid,
            "team_name": team,
            "stage_name": stage,
            "shot_outcome": "Goal",
            "play_pattern": "From Counter",
        }
        for uid in uids
    ]
    return SimpleNamespace(search_mode=mode, datasets=[SimpleNamespace(rows=rows)])


def test_golden_query_sets_match_schema_and_fixtures():
    fixtures = json.loads((EVAL_DIR / "pr_golden_fixtures.json").read_text(encoding="utf-8"))
    possessions = fixtures["possessions"]
    uids = [item["possession_uid"] for item in possessions]
    assert len(uids) == len(set(uids)) >= 8
    team_ids = {t["team_id"] for t in fixtures["teams"]}
    match_ids = {m["match_id"] for m in fixtures["matches"]}
    for match in fixtures["matches"]:
        assert match["home_team_id"] != match["away_team_id"]
        assert {match["home_team_id"], match["away_team_id"]} <= team_ids
    for item in possessions:
        assert item["match_id"] in match_ids
        assert item["team_id"] in team_ids
        assert 1 <= item["period"] <= 4
        assert 0 <= item["start_second"] <= 59
        assert item["duration_sec"] >= 0
        assert 0.0 <= item["max_xg"] <= 1.0
        vec = load_pr_fixtures.normalize_spatial_vector(item["spatial_vector"])
        assert np.isclose(np.linalg.norm(vec), 1.0, atol=1e-6)

    pr_queries = json.loads((EVAL_DIR / "pr_golden_queries.json").read_text(encoding="utf-8"))
    full_queries = json.loads((EVAL_DIR / "golden_queries.json").read_text(encoding="utf-8"))
    uid_set = set(uids)
    for label, cases in (("pr", pr_queries), ("full", full_queries)):
        ids = [c["id"] for c in cases]
        assert len(ids) == len(set(ids)), f"Duplicate IDs in {label} golden queries"
        for case in cases:
            SequenceFilters(**(case.get("filters") or {}))
            assert case["expected_possession_uids"]
            if label == "pr":
                assert set(case["expected_possession_uids"]) <= uid_set
                if case.get("reference_possession_uid"):
                    assert case["reference_possession_uid"] in uid_set


def test_run_eval_cli_writes_json_and_gates_thresholds(tmp_path, monkeypatch):
    golden_path = tmp_path / "golden.json"
    out_path = tmp_path / "summary.json"
    golden_path.write_text(
        json.dumps(
            [
                {
                    "id": "case_hit",
                    "category": "iconic_moment",
                    "query": "counter attack goal",
                    "filters": {"stage_name": "Final", "ended_in_goal": True},
                    "expected_team_name": "Alpha FC",
                    "expected_possession_uids": ["u1"],
                },
                {
                    "id": "case_miss",
                    "category": "tactical_pattern",
                    "query": "corner kick goal",
                    "filters": {"stage_name": "Final"},
                    "expected_team_name": "Alpha FC",
                    "expected_possession_uids": ["u9"],
                },
            ]
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(run_eval, "resolve_dsn", lambda dsn: "postgresql://unused")
    monkeypatch.setattr(run_eval, "get_inference_gateway", lambda: SimpleNamespace(cache=None))
    monkeypatch.setattr(
        run_eval,
        "search_tactical_sequences",
        lambda **kwargs: _fake_response(["u1", "u2"]),
    )

    summary_md_path = tmp_path / "summary.md"
    exit_code = run_eval.main(
        [
            "--golden", str(golden_path),
            "--output-json", str(out_path),
            "--summary-md", str(summary_md_path),
            "--summary-label", "PR Synthetic",
            "--min-recall-at-5", "0.80",
            "--min-mrr-at-10", "0.50",
        ]
    )
    assert exit_code == 1
    summary = json.loads(out_path.read_text(encoding="utf-8"))
    assert summary["total_cases"] == 2
    assert summary["recall_at_5"] == 0.5
    assert summary["mrr_at_10"] == 0.5
    assert summary["filter_compliance"] == 1.0
    assert summary["passed"] is False
    assert summary["thresholds"]["min_recall_at_5"] == 0.80
    assert [f["id"] for f in summary["failures"]] == ["case_miss"]
    md = summary_md_path.read_text(encoding="utf-8")
    assert "### Tactical Retrieval Eval Gate — PR Synthetic (FAIL)" in md
    assert "| Recall@5 | 0.5000 | >= 0.80 |" in md
    assert "`case_miss`" in md

    exit_code_relaxed = run_eval.main(
        [
            "--golden", str(golden_path),
            "--output-json", str(out_path),
            "--min-recall-at-5", "0.50",
            "--min-mrr-at-10", "0.50",
        ]
    )
    assert exit_code_relaxed == 0


def test_run_eval_fails_loudly_on_fts_fallback(tmp_path, monkeypatch):
    golden_path = tmp_path / "golden.json"
    golden_path.write_text(
        json.dumps(
            [
                {
                    "id": "case_fallback",
                    "category": "iconic_moment",
                    "query": "counter attack",
                    "filters": {},
                    "expected_possession_uids": ["u1"],
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(run_eval, "resolve_dsn", lambda dsn: "postgresql://unused")
    monkeypatch.setattr(run_eval, "get_inference_gateway", lambda: SimpleNamespace(cache=None))
    monkeypatch.setattr(
        run_eval,
        "search_tactical_sequences",
        lambda **kwargs: _fake_response(["u1"], mode="fts_fallback"),
    )

    with pytest.raises(RuntimeError, match="fell back to FTS"):
        run_eval.evaluate(golden_path)
