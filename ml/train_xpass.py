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
from mlflow.exceptions import MlflowException
from mlflow.models import infer_signature

from data.ingestion.db import resolve_dsn, resolve_env
from ml.xpass_features import (
    BASELINE_FEATURES,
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


def load_wc2022_passes(dsn: str | None = None) -> tuple[pd.DataFrame, np.ndarray, np.ndarray, str]:
    rows: list[np.ndarray] = []
    targets: list[int] = []
    revisions: set[str] = set()
    match_ids: list[int] = []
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
            match_ids.append(int(rec["match_id"]))
    if not rows:
        raise ValueError("No eligible World Cup 2022 passes found in PostgreSQL.")
    features = pd.DataFrame(np.vstack(rows), columns=FEATURE_NAMES, dtype=np.float32)
    return features, np.asarray(targets, dtype=np.int32), np.asarray(match_ids, dtype=np.int64), ",".join(sorted(revisions))


def _save_plots(
    out_dir: Path,
    run_label: str,
    evaluation_label: str,
    y_eval: np.ndarray,
    p_eval: np.ndarray,
    importances: np.ndarray | None,
    feature_names: tuple[str, ...],
) -> None:
    # Calibration reliability curve
    frac_pos, mean_pred = calibration_curve(y_eval, p_eval, n_bins=10, strategy="uniform")
    fig, ax = plt.subplots(figsize=(6, 5), dpi=130)
    ax.plot([0, 1], [0, 1], "--", color="#94a3b8", linewidth=1.2, label="Perfect calibration")
    ax.plot(mean_pred, frac_pos, "o-", color="#0f766e", linewidth=2, label=run_label)
    ax.set_xlabel("Mean predicted xPass")
    ax.set_ylabel("Observed completion rate")
    ax.set_title(f"{evaluation_label} — {run_label}")
    ax.legend(frameon=False)
    ax.grid(alpha=0.25)
    fig.tight_layout()
    fig.savefig(out_dir / "reliability_curve.png")
    plt.close(fig)

    # ROC & PR curves
    fpr, tpr, _ = roc_curve(y_eval, p_eval)
    prec, rec, _ = precision_recall_curve(y_eval, p_eval)
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.3), dpi=130)
    fig.suptitle(evaluation_label)
    axes[0].plot(fpr, tpr, color="#0f766e", linewidth=2)
    axes[0].plot([0, 1], [0, 1], "--", color="#94a3b8", linewidth=1)
    axes[0].set_title(f"ROC (AUC={roc_auc_score(y_eval, p_eval):.4f})")
    axes[0].set_xlabel("False positive rate")
    axes[0].set_ylabel("True positive rate")
    axes[0].grid(alpha=0.25)
    axes[1].plot(rec, prec, color="#0f172a", linewidth=2)
    axes[1].set_title(f"PR (AP={average_precision_score(y_eval, p_eval):.4f})")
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
    X_train: pd.DataFrame,
    y_train: np.ndarray,
    groups: np.ndarray,
    X_wc: pd.DataFrame,
    y_hold: np.ndarray,
    feature_names: tuple[str, ...],
    params: dict[str, Any],
    manifest: dict[str, Any],
    provenance: dict[str, Any],
    register: bool,
) -> dict[str, Any]:
    cv = StratifiedGroupKFold(n_splits=CV_FOLDS)
    oof_preds = np.zeros(len(y_train), dtype=np.float64)
    for train_idx, val_idx in cv.split(X_train, y_train, groups):
        fold_model = build_estimator()
        fold_model.fit(X_train.iloc[train_idx], y_train[train_idx])
        oof_preds[val_idx] = fold_model.predict_proba(X_train.iloc[val_idx])[:, 1]

    cv_metrics, cv_bins = compute_metrics(y_train, oof_preds, "cv")

    final_model = build_estimator()
    final_model.fit(X_train, y_train)
    hold_metrics = {}
    if provenance["refit_all_matches"]:
        # The refit sees every match, so only out-of-fold predictions can grade this corpus.
        evaluation_label = "WC 2022 5-fold match-grouped CV"
        y_eval, p_eval, bins = y_train, oof_preds, cv_bins
    else:
        evaluation_label = "WC 2022 hold-out"
        y_eval, p_eval = y_hold, final_model.predict_proba(X_wc)[:, 1]
        hold_metrics, bins = compute_metrics(y_eval, p_eval, "holdout_wc2022")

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
                **provenance,
            }
        )
        mlflow.log_metrics({**cv_metrics, **hold_metrics})

        with TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            _save_plots(out_dir, run_name, evaluation_label, y_eval, p_eval, importances, feature_names)
            calibration = {"evaluation": evaluation_label, "bins": bins} if provenance["refit_all_matches"] else bins
            (out_dir / "calibration_bins.json").write_text(json.dumps(calibration, indent=2) + "\n", encoding="utf-8")
            (out_dir / "dataset_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            (out_dir / "feature_schema.json").write_text(
                json.dumps(
                    {
                        "feature_schema_version": FEATURE_SCHEMA_VERSION,
                        "feature_names": list(feature_names),
                        "neutral_length": manifest["neutral_length"],
                        "dataset_key": provenance["dataset_key"],
                        "display_label": provenance["display_label"],
                        "train_match_count": provenance["train_match_count"],
                        "train_pass_count": provenance["train_pass_count"],
                        "refit_all_matches": provenance["refit_all_matches"],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            mlflow.log_artifacts(str(out_dir))

        sample = X_wc.iloc[:5]
        signature = infer_signature(sample, final_model.predict_proba(sample)[:, 1])
        model_info = mlflow.sklearn.log_model(
            sk_model=final_model,
            artifact_path="model",
            signature=signature,
            input_example=sample.iloc[:2],
            registered_model_name=MODEL_NAME if register else None,
        )
        registry_version = getattr(model_info, "registered_model_version", None)
        return {
            "run_name": run_name,
            "run_id": run.info.run_id,
            "registry_version": registry_version,
            "cv_metrics": cv_metrics,
            "holdout_metrics": hold_metrics,
        }


def main(dataset_dir: Path, tracking_uri: str, dsn: str | None, dataset: str = "external") -> None:
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(EXPERIMENT_NAME)

    X_wc, y_wc, wc_groups, wc_revision = load_wc2022_passes(dsn)
    wc_matches = len(np.unique(wc_groups))
    refit_all_matches = dataset == "wc2022"
    external_holdout = {}
    if refit_all_matches:
        if wc_matches != 64:
            raise ValueError(f"Expected all 64 World Cup 2022 matches in PostgreSQL, found {wc_matches}.")
        X_train, y_train, groups = X_wc, y_wc, wc_groups
        manifest = {
            "match_count": wc_matches,
            "pass_count": len(y_wc),
            "pass_scope": "open_play_only",
            "neutral_length": float(np.median(X_wc["length"])),
            "source_revision": wc_revision,
        }
        source_params = {}
        display_label = f"World Cup 2022 ({wc_matches} matches)"
        run_names = ("baseline-logreg-wc2022-geom", "logreg-wc2022-v1", "lightgbm-wc2022-v1")
        external_holdout = _read_external_reference(tracking_uri)
    else:
        df, manifest = load_training_dataset(dataset_dir)
        X_train = df[list(FEATURE_NAMES)].astype(np.float32)
        y_train = df["completed"].to_numpy(dtype=np.int32)
        groups = df["match_id"].to_numpy(dtype=np.int64)
        source_params = {
            "source_commit_sha": manifest["source_commit_sha"],
            "parquet_sha256": manifest["parquet_sha256"],
            "competition_count": len(manifest["competitions"]),
        }
        display_label = f"External open-data ({manifest['match_count']} matches)"
        run_names = ("baseline-logreg-geom", "logreg-full-v1", "lightgbm-v1")
        print(f"WC 2022 hold-out: {len(y_wc):,} passes ({wc_matches} matches, pos={y_wc.mean():.3f})")

    provenance = {
        **source_params,
        "dataset_key": dataset,
        "display_label": display_label,
        "refit_all_matches": refit_all_matches,
        "train_match_count": manifest["match_count"],
        "train_pass_count": manifest["pass_count"],
        "wc2022_source_revision": wc_revision,
        "wc2022_match_count": wc_matches,
        "wc2022_pass_count": len(y_wc),
    }
    print(f"Training corpus: {display_label}, {len(y_train):,} passes, pos={y_train.mean():.3f}")

    logreg_params = {"C": 1.0, "max_iter": 500}

    def build_logreg():
        return make_pipeline(StandardScaler(), LogisticRegression(random_state=SEED, **logreg_params))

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
    candidates = (
        ("logistic_regression_geom", build_logreg, BASELINE_FEATURES, logreg_params, False),
        ("logistic_regression", build_logreg, FEATURE_NAMES, logreg_params, True),
        ("lightgbm", lambda: lgb.LGBMClassifier(**lgb_params), FEATURE_NAMES, lgb_params, True),
    )

    results = [
        run_candidate(
            run_name=run_name,
            model_family=family,
            build_estimator=build,
            X_train=X_train[list(features)],
            y_train=y_train,
            groups=groups,
            X_wc=X_wc[list(features)],
            y_hold=y_wc,
            feature_names=features,
            params=params,
            manifest=manifest,
            provenance=provenance,
            register=register,
        )
        for run_name, (family, build, features, params, register) in zip(run_names, candidates, strict=True)
    ]

    print("\n=== Evaluation summary ===")
    for result in results:
        print(f"{result['run_name']} | reg_v={result['registry_version']} | run={result['run_id']}")
        print(_format_scores(result["cv_metrics"], "cv"))
        if result["holdout_metrics"]:
            print(_format_scores(result["holdout_metrics"], "holdout_wc2022"))
    if refit_all_matches:
        registered = (result for result in results if result["registry_version"])
        winner = min(registered, key=lambda result: result["cv_metrics"]["cv_brier_score"])
        print(f"WC 2022 winner by CV Brier score: {winner['run_name']} (v{winner['registry_version']})")
        if external_holdout:
            print(f"External v2 historical WC 2022 hold-out | {_format_scores(external_holdout, 'holdout_wc2022')}")


def _read_external_reference(tracking_uri: str) -> dict[str, float]:
    client = mlflow.MlflowClient(tracking_uri=tracking_uri)
    try:
        version = client.get_model_version(MODEL_NAME, "2")
    except MlflowException as exc:
        if exc.error_code == "RESOURCE_DOES_NOT_EXIST":
            return {}
        raise
    return {
        key: value
        for key, value in client.get_run(version.run_id).data.metrics.items()
        if key.startswith("holdout_wc2022_")
    }


def _format_scores(metrics: dict[str, float], prefix: str) -> str:
    return (
        f"{prefix} | Brier={metrics[f'{prefix}_brier_score']:.4f} "
        f"LogLoss={metrics[f'{prefix}_log_loss']:.4f} AUC={metrics[f'{prefix}_roc_auc']:.4f} "
        f"PR-AUC={metrics[f'{prefix}_pr_auc']:.4f} ECE={metrics[f'{prefix}_ece_10bin']:.4f}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=("external", "wc2022"), default="external")
    parser.add_argument("--dataset-dir", type=Path, default=DEFAULT_DATASET_DIR)
    parser.add_argument("--tracking-uri", default=resolve_env("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    parser.add_argument("--dsn", default=None)
    args = parser.parse_args()
    main(args.dataset_dir, args.tracking_uri, args.dsn, args.dataset)
