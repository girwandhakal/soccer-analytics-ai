"""Paired champion-vs-challenger promotion gate for xPass models."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

import numpy as np

from ml.drift_check import compute_ece_10bin
from ml.xpass_features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION, MODEL_NAME

DEFAULT_MIN_IMPROVEMENT = 0.0005
DEFAULT_MAX_BRIER_REGRESSION = 0.001
DEFAULT_MAX_ECE_REGRESSION = 0.005
DEFAULT_MIN_EVAL_SAMPLES = 500
DEFAULT_SEED = 42


def compute_gate_metrics(y_true: np.ndarray, y_prob: np.ndarray) -> dict[str, float]:
    """Compute probability quality metrics for one model on a shared hold-out slice."""
    from sklearn.metrics import average_precision_score, roc_auc_score

    y_t = np.asarray(y_true, dtype=np.int32)
    y_p = np.clip(np.asarray(y_prob, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    log_loss_val = float(-np.mean(y_t * np.log(y_p) + (1 - y_t) * np.log(1.0 - y_p)))
    brier_val = float(np.mean((y_p - y_t) ** 2))
    ece_val, _ = compute_ece_10bin(y_t, y_p)
    has_both_classes = len(np.unique(y_t)) >= 2
    return {
        "sample_count": int(len(y_t)),
        "log_loss": round(log_loss_val, 6),
        "brier_score": round(brier_val, 6),
        "ece_10bin": round(ece_val, 6),
        "roc_auc": round(float(roc_auc_score(y_t, y_p)), 6) if has_both_classes else 0.0,
        "pr_auc": round(float(average_precision_score(y_t, y_p)), 6) if has_both_classes else 0.0,
        "positive_rate": round(float(y_t.mean()), 6),
        "mean_predicted_prob": round(float(y_p.mean()), 6),
    }


def paired_match_bootstrap(
    y_true: np.ndarray,
    champion_probs: np.ndarray,
    challenger_probs: np.ndarray,
    match_ids: np.ndarray,
    *,
    n_iters: int = 500,
    seed: int = DEFAULT_SEED,
) -> dict[str, dict[str, float]]:
    """Estimate 95% CIs for (challenger - champion) via match-level block bootstrap."""
    y_t = np.asarray(y_true, dtype=np.float64)
    p_champ = np.clip(np.asarray(champion_probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    p_chall = np.clip(np.asarray(challenger_probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    groups = np.asarray(match_ids)

    # Pre-aggregate per-match loss sums and counts so resampling stays fast even at large N.
    champ_ll = -(y_t * np.log(p_champ) + (1.0 - y_t) * np.log(1.0 - p_champ))
    chall_ll = -(y_t * np.log(p_chall) + (1.0 - y_t) * np.log(1.0 - p_chall))
    ll_diff = chall_ll - champ_ll
    brier_diff = (p_chall - y_t) ** 2 - (p_champ - y_t) ** 2

    unique_matches, inverse = np.unique(groups, return_inverse=True)
    n_matches = len(unique_matches)
    match_counts = np.bincount(inverse, minlength=n_matches).astype(np.float64)
    match_ll_sum = np.bincount(inverse, weights=ll_diff, minlength=n_matches)
    match_brier_sum = np.bincount(inverse, weights=brier_diff, minlength=n_matches)

    rng = np.random.default_rng(seed)
    ll_samples = np.empty(n_iters, dtype=np.float64)
    brier_samples = np.empty(n_iters, dtype=np.float64)
    for i in range(n_iters):
        idx = rng.integers(0, n_matches, size=n_matches)
        total_w = float(match_counts[idx].sum())
        ll_samples[i] = float(match_ll_sum[idx].sum() / total_w)
        brier_samples[i] = float(match_brier_sum[idx].sum() / total_w)

    def _summarize(arr: np.ndarray) -> dict[str, float]:
        low, high = np.quantile(arr, [0.025, 0.975])
        return {
            "mean": round(float(arr.mean()), 6),
            "ci95_low": round(float(low), 6),
            "ci95_high": round(float(high), 6),
        }

    return {
        "delta_log_loss": _summarize(ll_samples),
        "delta_brier_score": _summarize(brier_samples),
        "match_count": {"value": int(n_matches)},
    }


def evaluate_promotion_gate(
    champion_metrics: dict[str, float],
    challenger_metrics: dict[str, float],
    *,
    min_improvement: float = DEFAULT_MIN_IMPROVEMENT,
    max_brier_regression: float = DEFAULT_MAX_BRIER_REGRESSION,
    max_ece_regression: float = DEFAULT_MAX_ECE_REGRESSION,
    bootstrap_ci: dict[str, dict[str, float]] | None = None,
    require_bootstrap_ci: bool = False,
) -> dict[str, Any]:
    """Decide whether challenger should replace @champion using metric deltas and guardrails."""
    delta_log_loss = float(challenger_metrics["log_loss"]) - float(champion_metrics["log_loss"])
    delta_brier = float(challenger_metrics["brier_score"]) - float(champion_metrics["brier_score"])
    delta_ece = float(challenger_metrics["ece_10bin"]) - float(champion_metrics["ece_10bin"])

    reasons: list[str] = []
    passed = True

    if delta_log_loss > -min_improvement:
        passed = False
        reasons.append(
            f"log_loss delta {delta_log_loss:+.6f} did not beat required margin <= {-min_improvement:+.6f}"
        )
    else:
        reasons.append(
            f"log_loss improved by {-delta_log_loss:.6f} (>= {min_improvement:.6f})"
        )

    if delta_brier > max_brier_regression:
        passed = False
        reasons.append(
            f"brier_score regressed by {delta_brier:+.6f} (> tolerance {max_brier_regression:.6f})"
        )

    if delta_ece > max_ece_regression:
        passed = False
        reasons.append(
            f"ece_10bin regressed by {delta_ece:+.6f} (> tolerance {max_ece_regression:.6f})"
        )

    if require_bootstrap_ci and bootstrap_ci is not None:
        ci_high = bootstrap_ci["delta_log_loss"]["ci95_high"]
        if ci_high >= 0.0:
            passed = False
            reasons.append(
                f"paired bootstrap 95% CI for delta_log_loss upper bound {ci_high:+.6f} >= 0.0"
            )

    return {
        "promote": passed,
        "reasons": reasons,
        "deltas": {
            "delta_log_loss": round(delta_log_loss, 6),
            "delta_brier_score": round(delta_brier, 6),
            "delta_ece_10bin": round(delta_ece, 6),
        },
        "thresholds": {
            "min_improvement": min_improvement,
            "max_brier_regression": max_brier_regression,
            "max_ece_regression": max_ece_regression,
            "require_bootstrap_ci": require_bootstrap_ci,
        },
    }


def _format_summary_md(report: dict[str, Any]) -> str:
    verdict = "PROMOTE" if report["decision"]["promote"] else "HOLD"
    champ = report["champion_metrics"]
    chall = report["challenger_metrics"]
    deltas = report["decision"]["deltas"]
    lines = [
        f"### xPass Promotion Gate: **{verdict}**",
        "",
        "| Metric | @champion | Candidate | Delta (cand - champ) |",
        "|---|---:|---:|---:|",
        f"| `log_loss` | {champ['log_loss']:.6f} | {chall['log_loss']:.6f} | {deltas['delta_log_loss']:+.6f} |",
        f"| `brier_score` | {champ['brier_score']:.6f} | {chall['brier_score']:.6f} | {deltas['delta_brier_score']:+.6f} |",
        f"| `ece_10bin` | {champ['ece_10bin']:.6f} | {chall['ece_10bin']:.6f} | {deltas['delta_ece_10bin']:+.6f} |",
        f"| `roc_auc` | {champ['roc_auc']:.6f} | {chall['roc_auc']:.6f} | {chall['roc_auc'] - champ['roc_auc']:+.6f} |",
        "",
        "**Reasons:**",
    ]
    for reason in report["decision"]["reasons"]:
        lines.append(f"- {reason}")
    return "\n".join(lines) + "\n"


def _load_mlflow_model_and_schema(tracking_uri: str, *, version: str | None = None, alias: str | None = None):
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    if alias is not None:
        mv = client.get_model_version_by_alias(MODEL_NAME, alias)
    elif version is not None:
        mv = client.get_model_version(MODEL_NAME, str(version))
    else:
        raise ValueError("Provide either version or alias.")
    run = client.get_run(mv.run_id)
    schema_version = run.data.params.get("feature_schema_version")
    model = mlflow.sklearn.load_model(f"models:/{MODEL_NAME}/{mv.version}")
    return mv, model, schema_version


def _load_eval_parquet(path: Path):
    import pandas as pd

    df = pd.read_parquet(path)
    missing = [name for name in (*FEATURE_NAMES, "completed", "match_id") if name not in df.columns]
    if missing:
        raise ValueError(f"Evaluation dataset missing required columns: {missing}")
    return (
        df[list(FEATURE_NAMES)].astype(np.float32),
        df["completed"].to_numpy(dtype=np.int32),
        df["match_id"].to_numpy(dtype=np.int64),
    )


def run_gate(
    *,
    tracking_uri: str,
    candidate_version: str,
    eval_parquet: Path,
    output_json: Path,
    summary_md: Path | None = None,
    min_improvement: float = DEFAULT_MIN_IMPROVEMENT,
    max_brier_regression: float = DEFAULT_MAX_BRIER_REGRESSION,
    max_ece_regression: float = DEFAULT_MAX_ECE_REGRESSION,
    min_eval_samples: int = DEFAULT_MIN_EVAL_SAMPLES,
    bootstrap_iters: int = 0,
    require_bootstrap_ci: bool = False,
    apply_promotion: bool = False,
    seed: int = DEFAULT_SEED,
) -> dict[str, Any]:
    X_eval, y_eval, match_ids = _load_eval_parquet(eval_parquet)
    if len(y_eval) < min_eval_samples:
        raise ValueError(
            f"Evaluation slice has {len(y_eval)} passes; minimum required is {min_eval_samples}."
        )

    champ_mv, champ_model, champ_schema = _load_mlflow_model_and_schema(tracking_uri, alias="champion")
    chall_mv, chall_model, chall_schema = _load_mlflow_model_and_schema(tracking_uri, version=candidate_version)

    if champ_schema and chall_schema and champ_schema != chall_schema:
        raise ValueError(
            f"Feature schema mismatch: @champion={champ_schema!r} vs v{chall_mv.version}={chall_schema!r}"
        )

    champ_probs = champ_model.predict_proba(X_eval)[:, 1]
    chall_probs = chall_model.predict_proba(X_eval)[:, 1]
    champ_metrics = compute_gate_metrics(y_eval, champ_probs)
    chall_metrics = compute_gate_metrics(y_eval, chall_probs)

    bootstrap_ci = None
    if bootstrap_iters > 0:
        bootstrap_ci = paired_match_bootstrap(
            y_eval,
            champ_probs,
            chall_probs,
            match_ids,
            n_iters=bootstrap_iters,
            seed=seed,
        )

    decision = evaluate_promotion_gate(
        champ_metrics,
        chall_metrics,
        min_improvement=min_improvement,
        max_brier_regression=max_brier_regression,
        max_ece_regression=max_ece_regression,
        bootstrap_ci=bootstrap_ci,
        require_bootstrap_ci=require_bootstrap_ci,
    )

    promoted = False
    if decision["promote"] and apply_promotion:
        from ml.promote_xpass import promote

        promote(tracking_uri=tracking_uri, version=str(chall_mv.version), alias="champion")
        promoted = True

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "model_name": MODEL_NAME,
        "feature_schema_version": chall_schema or FEATURE_SCHEMA_VERSION,
        "champion_version": str(champ_mv.version),
        "candidate_version": str(chall_mv.version),
        "eval_parquet": str(eval_parquet),
        "eval_samples": int(len(y_eval)),
        "eval_matches": int(len(np.unique(match_ids))),
        "champion_metrics": champ_metrics,
        "challenger_metrics": chall_metrics,
        "bootstrap_ci": bootstrap_ci,
        "decision": decision,
        "apply_promotion": apply_promotion,
        "promoted": promoted,
    }

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if summary_md is not None:
        summary_md.parent.mkdir(parents=True, exist_ok=True)
        with summary_md.open("a", encoding="utf-8") as handle:
            handle.write(_format_summary_md(report))
    return report


def main(argv: list[str] | None = None) -> int:
    from data.ingestion.db import resolve_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate-version", required=True)
    parser.add_argument("--eval-parquet", type=Path, required=True)
    parser.add_argument("--tracking-uri", default=resolve_env("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--summary-md", type=Path, default=None)
    parser.add_argument("--min-improvement", type=float, default=DEFAULT_MIN_IMPROVEMENT)
    parser.add_argument("--max-brier-regression", type=float, default=DEFAULT_MAX_BRIER_REGRESSION)
    parser.add_argument("--max-ece-regression", type=float, default=DEFAULT_MAX_ECE_REGRESSION)
    parser.add_argument("--min-eval-samples", type=int, default=DEFAULT_MIN_EVAL_SAMPLES)
    parser.add_argument("--bootstrap-iters", type=int, default=0)
    parser.add_argument("--require-bootstrap-ci", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Promote candidate to @champion if gate passes.")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate only without changing registry aliases.")
    args = parser.parse_args(argv)

    apply_promotion = bool(args.apply and not args.dry_run)
    report = run_gate(
        tracking_uri=args.tracking_uri,
        candidate_version=args.candidate_version,
        eval_parquet=args.eval_parquet,
        output_json=args.output_json,
        summary_md=args.summary_md,
        min_improvement=args.min_improvement,
        max_brier_regression=args.max_brier_regression,
        max_ece_regression=args.max_ece_regression,
        min_eval_samples=args.min_eval_samples,
        bootstrap_iters=args.bootstrap_iters,
        require_bootstrap_ci=args.require_bootstrap_ci,
        apply_promotion=apply_promotion,
    )
    verdict = "PROMOTE" if report["decision"]["promote"] else "HOLD"
    print(f"Gate verdict: {verdict} | promoted={report['promoted']} | report={args.output_json}")
    return 0 if report["decision"]["promote"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
