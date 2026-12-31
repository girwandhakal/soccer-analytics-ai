"""Unit tests for ml.promotion_gate decision logic and safety guards."""

from __future__ import annotations

import numpy as np

from ml.promotion_gate import (
    evaluate_promotion_gate,
    paired_match_bootstrap,
)


def _metrics(*, log_loss: float, brier: float, ece: float) -> dict[str, float]:
    return {
        "sample_count": 2000,
        "log_loss": log_loss,
        "brier_score": brier,
        "ece_10bin": ece,
        "roc_auc": 0.80,
        "pr_auc": 0.90,
        "positive_rate": 0.82,
        "mean_predicted_prob": 0.82,
    }


def test_clear_improvement_promotes() -> None:
    champ = _metrics(log_loss=0.4100, brier=0.1250, ece=0.0150)
    chall = _metrics(log_loss=0.4050, brier=0.1235, ece=0.0145)
    decision = evaluate_promotion_gate(champ, chall)
    assert decision["promote"] is True
    assert decision["deltas"]["delta_log_loss"] == -0.005


def test_tiny_noise_improvement_holds() -> None:
    champ = _metrics(log_loss=0.4100, brier=0.1250, ece=0.0150)
    chall = _metrics(log_loss=0.4098, brier=0.1249, ece=0.0150)
    decision = evaluate_promotion_gate(champ, chall, min_improvement=0.0005)
    assert decision["promote"] is False
    assert any("did not beat required margin" in r for r in decision["reasons"])


def test_ece_regression_blocks_promotion() -> None:
    champ = _metrics(log_loss=0.4100, brier=0.1250, ece=0.0100)
    chall = _metrics(log_loss=0.4050, brier=0.1240, ece=0.0200)
    decision = evaluate_promotion_gate(champ, chall, max_ece_regression=0.005)
    assert decision["promote"] is False
    assert any("ece_10bin regressed" in r for r in decision["reasons"])


def test_brier_regression_blocks_promotion() -> None:
    champ = _metrics(log_loss=0.4100, brier=0.1250, ece=0.0100)
    chall = _metrics(log_loss=0.4050, brier=0.1270, ece=0.0100)
    decision = evaluate_promotion_gate(champ, chall, max_brier_regression=0.001)
    assert decision["promote"] is False
    assert any("brier_score regressed" in r for r in decision["reasons"])


def test_paired_match_bootstrap_is_deterministic_and_flags_ci() -> None:
    rng = np.random.default_rng(42)
    n = 1200
    match_ids = np.repeat(np.arange(20), n // 20)
    y_true = rng.binomial(1, 0.8, size=n)
    champ_probs = np.clip(0.5 * np.ones(n), 1e-4, 1 - 1e-4)
    chall_probs = np.clip(np.where(y_true == 1, 0.85, 0.25), 1e-4, 1 - 1e-4)

    ci_1 = paired_match_bootstrap(y_true, champ_probs, chall_probs, match_ids, n_iters=200, seed=7)
    ci_2 = paired_match_bootstrap(y_true, champ_probs, chall_probs, match_ids, n_iters=200, seed=7)
    assert ci_1 == ci_2
    assert ci_1["match_count"]["value"] == 20
    assert ci_1["delta_log_loss"]["ci95_high"] < 0.0

    champ = _metrics(log_loss=0.69, brier=0.25, ece=0.30)
    chall = _metrics(log_loss=0.20, brier=0.05, ece=0.05)
    pass_decision = evaluate_promotion_gate(champ, chall, bootstrap_ci=ci_1, require_bootstrap_ci=True)
    assert pass_decision["promote"] is True

    bad_ci = {
        "delta_log_loss": {"mean": -0.001, "ci95_low": -0.004, "ci95_high": 0.002},
        "delta_brier_score": {"mean": 0.0, "ci95_low": -0.001, "ci95_high": 0.001},
    }
    fail_decision = evaluate_promotion_gate(champ, chall, bootstrap_ci=bad_ci, require_bootstrap_ci=True)
    assert fail_decision["promote"] is False
    assert any("bootstrap 95% CI" in r for r in fail_decision["reasons"])
