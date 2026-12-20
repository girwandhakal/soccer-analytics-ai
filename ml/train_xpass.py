"""Train, evaluate, calibrate, and register xPass models in MLflow."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import lightgbm as lgb
import matplotlib
import numpy as np
import pandas as pd
import psycopg
from psycopg.rows import dict_row
from sklearn.calibration import calibration_curve
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, log_loss, roc_auc_score, roc_curve, precision_recall_curve
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

import mlflow
from mlflow.models import infer_signature

from data.ingestion.db import resolve_dsn, resolve_env
from ml.xpass_features import (
    BASELINE_FEATURES,
    BASELINE_INDICES,
    ELIGIBLE_INCOMPLETE_OUTCOMES,
    EXCLUDED_SET_PIECE_TYPES,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    HEIGHT_LEVELS,
    HOLDOUT_COMPETITION_ID,
    HOLDOUT_SEASON_ID,
    MODEL_NAME,
    PITCH_LENGTH,
    PITCH_WIDTH,
    derive_feature_vector,
    file_sha256,
)

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET_DIR = PROJECT_ROOT / "data" / "raw" / "xpass-train"
EXPERIMENT_NAME = "xpass-world-cup"
SEED = 42
CV_FOLDS = 5

HOLDOUT_SQL = """
    SELECT e.event_id::text AS event_id,
           e.match_id,
           m.source_revision,
           e.location_x AS start_x,
           e.location_y AS start_y,
           p.end_location_x AS end_x,
           p.end_location_y AS end_y,
           e.under_pressure,
           p.height_name,
           p.is_cross,
           p.pass_type_name,
           p.outcome_name
    FROM core.passes p
    JOIN core.events e ON e.event_id = p.event_id
    JOIN core.matches m ON m.match_id = e.match_id
    WHERE m.competition_id = %s
      AND m.season_id = %s
      AND e.period < 5
      AND e.location_x IS NOT NULL
      AND e.location_y IS NOT NULL
      AND p.end_location_x IS NOT NULL
      AND p.end_location_y IS NOT NULL
    ORDER BY e.match_id, e.event_index
"""


def _ece_10bin(y_true: np.ndarray, y_prob: np.ndarray) -> tuple[float, list[dict[str, float]]]:
    bins = np.linspace(0.0, 1.0, 11)
    indices = np.clip(np.digitize(y_prob, bins[1:-1], right=False), 0, 9)
    total = float(len(y_true))
    ece = 0.0
    table: list[dict[str, float]] = []
    for idx in range(10):
        mask = indices == idx
        count = int(mask.sum())
        if count == 0:
            continue
        mean_pred = float(y_prob[mask].mean())
        mean_true = float(y_true[mask].mean())
        ece += (count / total) * abs(mean_true - mean_pred)
        table.append(
            {
                "bin_low": round(float(bins[idx]), 2),
                "bin_high": round(float(bins[idx + 1]), 2),
                "count": count,
                "mean_predicted": round(mean_pred, 5),
                "mean_observed": round(mean_true, 5),
            }
        )
    return float(ece), table


def compute_metrics(y_true: np.ndarray, y_prob: np.ndarray, prefix: str) -> tuple[dict[str, float], list[dict[str, float]]]:
    clipped = np.clip(y_prob, 1e-6, 1.0 - 1e-6)
    ece, bins = _ece_10bin(y_true, clipped)
    metrics = {
        f"{prefix}_log_loss": float(log_loss(y_true, clipped)),
        f"{prefix}_brier_score": float(brier_score_loss(y_true, clipped)),
        f"{prefix}_roc_auc": float(roc_auc_score(y_true, clipped)),
        f"{prefix}_pr_auc": float(average_precision_score(y_true, clipped)),
        f"{prefix}_ece_10bin": ece,
        f"{prefix}_positive_rate": float(y_true.mean()),
        f"{prefix}_mean_predicted_prob": float(clipped.mean()),
    }
    return metrics, bins


def load_training_dataset(dataset_dir: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    manifest = json.loads((dataset_dir / "manifest.json").read_text(encoding="utf-8"))
    parquet_path = dataset_dir / "passes.parquet"
    if file_sha256(parquet_path) != manifest["parquet_sha256"]:
        raise ValueError("Training passes.parquet SHA-256 mismatch against manifest.json")
    df = pd.read_parquet(parquet_path)
    if ((df["competition_id"] == HOLDOUT_COMPETITION_ID) & (df["season_id"] == HOLDOUT_SEASON_ID)).any():
        raise ValueError("Hold-out World Cup 2022 rows detected inside training dataset!")
    return df, manifest


def load_wc2022_holdout(dsn: str | None = None) -> tuple[np.ndarray, np.ndarray, str, int]:
    rows: list[np.ndarray] = []
    targets: list[int] = []
    revisions: set[str] = set()
    match_ids: set[int] = set()
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        for rec in conn.execute(HOLDOUT_SQL, (HOLDOUT_COMPETITION_ID, HOLDOUT_SEASON_ID)):
            if rec["pass_type_name"] in EXCLUDED_SET_PIECE_TYPES:
                continue
            outcome = rec["outcome_name"]
            if outcome is None:
                y = 1
            elif outcome in ELIGIBLE_INCOMPLETE_OUTCOMES:
                y = 0
            else:
                continue
            sx, sy = float(rec["start_x"]), float(rec["start_y"])
            ex, ey = float(rec["end_x"]), float(rec["end_y"])
            if not (0.0 <= sx <= PITCH_LENGTH and 0.0 <= sy <= PITCH_WIDTH):
                continue
            if not (0.0 <= ex <= PITCH_LENGTH and 0.0 <= ey <= PITCH_WIDTH):
                continue
            if abs(ex - sx) <= 1e-6 and abs(ey - sy) <= 1e-6:
                continue
            height = rec["height_name"] if rec["height_name"] in HEIGHT_LEVELS else "Ground Pass"
            rows.append(
                derive_feature_vector(
                    start_x=sx,
                    start_y=sy,
                    end_x=ex,
                    end_y=ey,
                    under_pressure=bool(rec["under_pressure"]),
                    height_name=height,
                    is_cross=bool(rec["is_cross"]),
                )
            )
            targets.append(y)
            revisions.add(str(rec["source_revision"]))
            match_ids.add(int(rec["match_id"]))
    if not rows:
        raise ValueError("No eligible World Cup 2022 hold-out passes found in PostgreSQL.")
    return np.vstack(rows).astype(np.float32), np.asarray(targets, dtype=np.int32), ",".join(sorted(revisions)), len(match_ids)


def _save_plots(
    out_dir: Path,
    run_label: str,
    y_hold: np.ndarray,
    p_hold: np.ndarray,
    importances: np.ndarray | None,
    feature_names: tuple[str, ...],
) -> None:
    # Calibration reliability curve
    frac_pos, mean_pred = calibration_curve(y_hold, p_hold, n_bins=10, strategy="uniform")
    fig, ax = plt.subplots(figsize=(6, 5), dpi=130)
    ax.plot([0, 1], [0, 1], "--", color="#94a3b8", linewidth=1.2, label="Perfect calibration")
    ax.plot(mean_pred, frac_pos, "o-", color="#0f766e", linewidth=2, label=run_label)
    ax.set_xlabel("Mean predicted xPass")
    ax.set_ylabel("Observed completion rate")
    ax.set_title(f"WC 2022 Hold-out Calibration — {run_label}")
    ax.legend(frameon=False)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(out_dir / "reliability_curve.png")
    plt.close(fig)

    # ROC & PR curves
    fpr, tpr, _ = roc_curve(y_hold, p_hold)
    prec, rec, _ = precision_recall_curve(y_hold, p_hold)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.3), dpi=130)
    axes[0].plot(fpr, tpr, color="#0f766e", linewidth=2)
    axes[0].plot([0, 1], [0, 1], "--", color="#94a3b8", linewidth=1)
    axes[0].set_title(f"ROC (AUC={roc_auc_score(y_hold, p_hold):.4f})")
    axes[0].set_xlabel("False positive rate")
    axes[0].set_ylabel("True positive rate")
    axes[0].grid(alpha=0.25)
    axes[1].plot(rec, prec, color="#0f172a", linewidth=2)
    axes[1].set_title(f"PR (AP={average_precision_score(y_hold, p_hold):.4f})")
    axes[1].set_xlabel("Recall")
    axes[1].set_ylabel("Precision")
    axes[1].grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(out_dir / "roc_pr_curves.png")
    plt.close(fig)

    if importances is not None:
        order = np.argsort(np.abs(importances))
        fig, ax = plt.subplots(figsize=(7, 5.2), dpi=130)
        ax.barh([feature_names[i] for i in order], importances[order], color="#0f766e")
        ax.set_title(f"Feature Importance — {run_label}")
        ax.grid(axis="x", alpha=0.25)
        fig.tight_layout()
        fig.savefig(out_dir / "feature_importance.png")
        plt.close(fig)


def run_candidate(
    *,
    run_name: str,
    model_family: str,
    build_estimator,
    X_train: np.ndarray,
    y_train: np.ndarray,
    groups: np.ndarray,
    X_hold: np.ndarray,
    y_hold: np.ndarray,
    feature_names: tuple[str, ...],
    params: dict[str, Any],
    manifest: dict[str, Any],
    wc_revision: str,
    wc_matches: int,
    flavor: str,
) -> dict[str, Any]:
    cv = StratifiedGroupKFold(n_splits=CV_FOLDS)
    oof_preds = np.zeros(len(y_train), dtype=np.float64)
    for train_idx, val_idx in cv.split(X_train, y_train, groups):
        fold_model = build_estimator()
        fold_model.fit(X_train[train_idx], y_train[train_idx])
        oof_preds[val_idx] = fold_model.predict_proba(X_train[val_idx])[:, 1]

    cv_metrics, _ = compute_metrics(y_train, oof_preds, "cv")

    final_model = build_estimator()
    final_model.fit(X_train, y_train)
    hold_preds = final_model.predict_proba(X_hold)[:, 1]
    hold_metrics, hold_bins = compute_metrics(y_hold, hold_preds, "holdout_wc2022")

    importances = None
    if hasattr(final_model, "feature_importances_"):
        importances = np.asarray(final_model.feature_importances_, dtype=np.float64)
    elif hasattr(final_model, "named_steps") and "logisticregression" in final_model.named_steps:
        importances = np.asarray(final_model.named_steps["logisticregression"].coef_[0], dtype=np.float64)

    with mlflow.start_run(run_name=run_name) as run:
        mlflow.log_params(
            {
                **params,
                "model_family": model_family,
                "feature_schema_version": FEATURE_SCHEMA_VERSION,
                "feature_count": len(feature_names),
                "pass_scope": manifest["pass_scope"],
                "cv_folds": CV_FOLDS,
                "seed": SEED,
                "source_commit_sha": manifest["source_commit_sha"],
                "parquet_sha256": manifest["parquet_sha256"],
                "competition_count": len(manifest["competitions"]),
                "train_match_count": manifest["match_count"],
                "train_pass_count": manifest["pass_count"],
                "wc2022_source_revision": wc_revision,
                "wc2022_match_count": wc_matches,
                "wc2022_pass_count": int(len(y_hold)),
            }
        )
        mlflow.log_metrics({**cv_metrics, **hold_metrics})

        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            _save_plots(out_dir, run_name, y_hold, hold_preds, importances, feature_names)
            (out_dir / "calibration_bins.json").write_text(json.dumps(hold_bins, indent=2) + "\n", encoding="utf-8")
            (out_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (out_dir / "feature_schema.json").write_text(
                json.dumps(
                    {
                        "feature_schema_version": FEATURE_SCHEMA_VERSION,
                        "feature_names": list(feature_names),
                        "neutral_length": manifest["neutral_length"],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            mlflow.log_artifacts(str(out_dir))

        sample_in = X_hold[:5]
        signature = infer_signature(sample_in, final_model.predict_proba(sample_in)[:, 1])
        model_info = mlflow.sklearn.log_model(
            sk_model=final_model,
            artifact_path="model",
            signature=signature,
            input_example=sample_in[:2],
            registered_model_name=MODEL_NAME if flavor != "baseline_only" else None,
        )
        registry_version = getattr(model_info, "registered_model_version", None)
        return {
            "run_name": run_name,
            "run_id": run.info.run_id,
            "registry_version": registry_version,
            "cv_brier": cv_metrics["cv_brier_score"],
            "cv_log_loss": cv_metrics["cv_log_loss"],
            "cv_auc": cv_metrics["cv_roc_auc"],
            "hold_brier": hold_metrics["holdout_wc2022_brier_score"],
            "hold_log_loss": hold_metrics["holdout_wc2022_log_loss"],
            "hold_auc": hold_metrics["holdout_wc2022_roc_auc"],
            "hold_pr_auc": hold_metrics["holdout_wc2022_pr_auc"],
            "hold_ece": hold_metrics["holdout_wc2022_ece_10bin"],
        }


def main(dataset_dir: Path, tracking_uri: str, dsn: str | None) -> None:
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT_NAME)

    df, manifest = load_training_dataset(dataset_dir)
    X_full = df[list(FEATURE_NAMES)].to_numpy(dtype=np.float32)
    y_train = df["completed"].to_numpy(dtype=np.int32)
    groups = df["match_id"].to_numpy(dtype=np.int64)

    X_hold_full, y_hold, wc_revision, wc_matches = load_wc2022_holdout(dsn)
    print(
        f"Training corpus: {len(y_train):,} passes ({manifest['match_count']} matches, pos={y_train.mean():.3f}) | "
        f"WC 2022 hold-out: {len(y_hold):,} passes ({wc_matches} matches, pos={y_hold.mean():.3f})"
    )

    results = []

    # 1. Baseline: distance + angle only
    results.append(
        run_candidate(
            run_name="baseline-logreg-geom",
            model_family="logistic_regression_geom",
            build_estimator=lambda: make_pipeline(
                StandardScaler(),
                LogisticRegression(C=1.0, max_iter=500, random_state=SEED),
            ),
            X_train=X_full[:, BASELINE_INDICES],
            y_train=y_train,
            groups=groups,
            X_hold=X_hold_full[:, BASELINE_INDICES],
            y_hold=y_hold,
            feature_names=BASELINE_FEATURES,
            params={"C": 1.0, "max_iter": 500},
            manifest=manifest,
            wc_revision=wc_revision,
            wc_matches=wc_matches,
            flavor="baseline_only",
        )
    )

    # 2. Full-feature regularized Logistic Regression
    results.append(
        run_candidate(
            run_name="logreg-full-v1",
            model_family="logistic_regression",
            build_estimator=lambda: make_pipeline(
                StandardScaler(),
                LogisticRegression(C=1.0, max_iter=500, random_state=SEED),
            ),
            X_train=X_full,
            y_train=y_train,
            groups=groups,
            X_hold=X_hold_full,
            y_hold=y_hold,
            feature_names=FEATURE_NAMES,
            params={"C": 1.0, "max_iter": 500},
            manifest=manifest,
            wc_revision=wc_revision,
            wc_matches=wc_matches,
            flavor="register",
        )
    )

    # 3. Regularized LightGBM (tuned for smooth calibrated probabilities)
    lgb_params = {
        "n_estimators": 350,
        "learning_rate": 0.05,
        "num_leaves": 31,
        "min_child_samples": 120,
        "subsample": 0.85,
        "subsample_freq": 1,
        "colsample_bytree": 0.85,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "random_state": SEED,
        "n_jobs": -1,
        "verbose": -1,
    }
    results.append(
        run_candidate(
            run_name="lightgbm-v1",
            model_family="lightgbm",
            build_estimator=lambda: lgb.LGBMClassifier(**lgb_params),
            X_train=X_full,
            y_train=y_train,
            groups=groups,
            X_hold=X_hold_full,
            y_hold=y_hold,
            feature_names=FEATURE_NAMES,
            params=lgb_params,
            manifest=manifest,
            wc_revision=wc_revision,
            wc_matches=wc_matches,
            flavor="register",
        )
    )

    print("\n=== Summary (CV vs. untouched WC 2022 hold-out) ===")
    for r in results:
        print(
            f"{r['run_name']:24s} | reg_v={str(r['registry_version']):>4s} | "
            f"CV Brier={r['cv_brier']:.4f} AUC={r['cv_auc']:.4f} | "
            f"WC22 Brier={r['hold_brier']:.4f} LogLoss={r['hold_log_loss']:.4f} "
            f"AUC={r['hold_auc']:.4f} PR={r['hold_pr_auc']:.4f} ECE={r['hold_ece']:.4f} | run={r['run_id'][:8]}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--tracking-uri", default=resolve_env("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args()
    main(args.dataset_dir, args.tracking_uri, args.dsn)
