"""Unit tests for ml.drift_check feature and calibration drift detection."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
from sklearn.metrics import brier_score_loss, log_loss

from ml.drift_check import (
    _exit_code_for_status,
    build_drift_report,
    compute_ece_10bin,
    compute_ks_2samp,
    compute_outcome_metrics,
    compute_psi_binary,
    compute_psi_continuous,
    render_html_report,
)
from ml.xpass_features import FEATURE_NAMES


def _synthetic_features(n: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    data = rng.normal(loc=10.0, scale=3.0, size=(n, len(FEATURE_NAMES))).astype(np.float64)
    binary_names = {
        "starts_in_box",
        "ends_in_box",
        "starts_in_own_box",
        "crosses_halfway",
        "under_pressure",
        "is_low_pass",
        "is_high_pass",
        "is_cross",
    }
    for idx, name in enumerate(FEATURE_NAMES):
        if name in binary_names:
            data[:, idx] = rng.binomial(1, 0.25, size=n).astype(np.float64)
    return data


def test_identical_distributions_report_ok() -> None:
    ref = _synthetic_features(2000, seed=1)
    cur = _synthetic_features(2000, seed=2)
    report = build_drift_report(ref, cur, reference_label="ref", current_label="cur")

    assert report["status"] == "ok"
    assert report["reference_count"] == 2000
    assert report["current_count"] == 2000
    assert len(report["features"]) == len(FEATURE_NAMES)
    for feat in report["features"]:
        assert feat["psi"] < 0.05
        assert feat["status"] == "ok"
        if feat["kind"] == "continuous":
            assert feat["ks_statistic"] < 0.05


def test_shifted_continuous_and_binary_features_detect_drift() -> None:
    ref = _synthetic_features(2000, seed=10)
    cur = _synthetic_features(2000, seed=11)
    length_idx = FEATURE_NAMES.index("length")
    pressure_idx = FEATURE_NAMES.index("under_pressure")
    cur[:, length_idx] += 8.0
    cur[:, pressure_idx] = (np.random.default_rng(12).random(2000) < 0.80).astype(np.float64)

    report = build_drift_report(ref, cur)
    by_name = {f["name"]: f for f in report["features"]}

    assert report["status"] == "drift"
    assert by_name["length"]["status"] == "drift"
    assert by_name["length"]["psi"] >= 0.25
    assert by_name["length"]["ks_statistic"] > 0.40
    assert by_name["length"]["ks_p_value"] < 1e-6
    assert by_name["under_pressure"]["status"] == "drift"
    assert by_name["under_pressure"]["psi"] >= 0.25
    assert by_name["under_pressure"]["rate_delta"] > 0.40


def test_zero_count_bins_are_smoothed_without_nan_or_inf() -> None:
    ref = np.linspace(0.0, 10.0, 1000)
    cur = np.full(500, 100.0)
    psi, edges = compute_psi_continuous(ref, cur, n_bins=10)
    assert math.isfinite(psi)
    assert psi > 0.25
    assert len(edges) == 11

    bin_psi = compute_psi_binary(np.zeros(500), np.ones(500))
    assert math.isfinite(bin_psi)
    assert bin_psi > 0.25


def test_large_n_tiny_shift_does_not_false_alarm() -> None:
    rng = np.random.default_rng(99)
    ref = _synthetic_features(10000, seed=99)
    cur = ref.copy()
    # A 0.20 shift on std=3.0 at N=10,000 is statistically significant (p < 0.01) but below D=0.05.
    length_idx = FEATURE_NAMES.index("length")
    cur[:, length_idx] = ref[:, length_idx] + rng.normal(loc=0.20, scale=0.01, size=len(ref))

    stat, p_val = compute_ks_2samp(ref[:, length_idx], cur[:, length_idx])
    assert stat < 0.05
    assert p_val < 0.01

    report = build_drift_report(ref, cur)
    length_feat = next(f for f in report["features"] if f["name"] == "length")
    assert length_feat["status"] == "ok"
    assert report["status"] == "ok"


def test_insufficient_samples_short_circuits() -> None:
    ref = _synthetic_features(1000, seed=1)
    cur = _synthetic_features(120, seed=2)
    report = build_drift_report(ref, cur, min_samples=500)
    assert report["status"] == "insufficient_data"
    assert report["features"] == []


def test_outcome_metrics_and_self_contained_html_report(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    y_true = rng.binomial(1, 0.8, size=1000)
    y_prob = np.clip(0.8 + rng.normal(0.0, 0.1, size=1000), 0.01, 0.99)
    metrics = compute_outcome_metrics(
        y_true,
        y_prob,
        baseline_metrics={"log_loss": 0.45, "brier_score": 0.14, "ece_10bin": 0.02},
    )
    assert math.isclose(metrics["log_loss"], log_loss(y_true, y_prob), abs_tol=1e-5)
    assert math.isclose(metrics["brier_score"], brier_score_loss(y_true, y_prob), abs_tol=1e-5)
    expected_ece, bins = compute_ece_10bin(y_true, y_prob)
    assert math.isclose(metrics["ece_10bin"], expected_ece, abs_tol=1e-5)
    assert len(bins) >= 1

    ref = _synthetic_features(1000, seed=3)
    cur = _synthetic_features(1000, seed=4)
    report = build_drift_report(ref, cur, y_true=y_true, y_prob=y_prob)
    html_out = render_html_report(report)
    assert "xPass Drift Report" in html_out
    assert "http://" not in html_out
    assert "https://" not in html_out
    assert "<svg" in html_out

    json_path = tmp_path / "drift.json"
    json_path.write_text(json.dumps(report), encoding="utf-8")
    assert json.loads(json_path.read_text(encoding="utf-8"))["calibration"]["ece_10bin"] == metrics["ece_10bin"]


def test_exit_codes() -> None:
    assert _exit_code_for_status("ok", fail_on_warning=True) == 0
    assert _exit_code_for_status("insufficient_data", fail_on_warning=True) == 0
    assert _exit_code_for_status("warning", fail_on_warning=False) == 0
    assert _exit_code_for_status("warning", fail_on_warning=True) == 1
    assert _exit_code_for_status("drift", fail_on_warning=False) == 1
