"""Feature and calibration drift detection CLI for xPass models."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import html
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from ml.xpass_features import (
    ELIGIBLE_INCOMPLETE_OUTCOMES,
    EXCLUDED_SET_PIECE_TYPES,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    HEIGHT_LEVELS,
    PITCH_LENGTH,
    PITCH_WIDTH,
    derive_feature_vector,
    file_sha256,
)

BINARY_FEATURES: frozenset[str] = frozenset(
    {
        "starts_in_box",
        "ends_in_box",
        "starts_in_own_box",
        "crosses_halfway",
        "under_pressure",
        "is_low_pass",
        "is_high_pass",
        "is_cross",
    }
)
KEY_FEATURES: tuple[str, ...] = (
    "length",
    "sin_angle",
    "cos_angle",
    "is_low_pass",
    "is_high_pass",
    "under_pressure",
    "is_cross",
)

DEFAULT_PSI_WARNING = 0.10
DEFAULT_PSI_DRIFT = 0.25
DEFAULT_KS_STAT_THRESHOLD = 0.05
DEFAULT_KS_ALPHA = 0.01
DEFAULT_MIN_SAMPLES = 500
DEFAULT_NUM_BINS = 10
DEFAULT_EPSILON = 1e-4
DEFAULT_CAL_DEGRADATION_TOL = 0.005

_COMPETITION_SQL = """
    SELECT e.location_x AS start_x,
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


def _smooth_and_normalize(counts: np.ndarray, epsilon: float) -> np.ndarray:
    total = float(counts.sum())
    if total <= 0.0:
        return np.full_like(counts, 1.0 / len(counts), dtype=np.float64)
    props = counts.astype(np.float64) / total
    props = np.maximum(props, epsilon)
    return props / props.sum()


def compute_psi_from_proportions(
    ref_counts: np.ndarray,
    cur_counts: np.ndarray,
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> float:
    """Compute smoothed Population Stability Index (Jeffreys divergence)."""
    p = _smooth_and_normalize(np.asarray(ref_counts, dtype=np.float64), epsilon)
    q = _smooth_and_normalize(np.asarray(cur_counts, dtype=np.float64), epsilon)
    return float(np.sum((q - p) * np.log(q / p)))


def compute_psi_continuous(
    reference: np.ndarray,
    current: np.ndarray,
    *,
    n_bins: int = DEFAULT_NUM_BINS,
    epsilon: float = DEFAULT_EPSILON,
) -> tuple[float, list[float]]:
    """Compute quantile-binned PSI using edges derived solely from reference."""
    ref = np.asarray(reference, dtype=np.float64)
    cur = np.asarray(current, dtype=np.float64)
    quantiles = np.linspace(0.0, 1.0, n_bins + 1)
    edges = np.unique(np.quantile(ref, quantiles))
    if len(edges) < 2:
        return 0.0, [float(edges[0]), float(edges[0])]

    # Open outer edges so out-of-range current values fall into the boundary bins.
    inner_edges = edges[1:-1]
    ref_bin_idx = np.digitize(ref, inner_edges, right=False)
    cur_bin_idx = np.digitize(cur, inner_edges, right=False)
    num_bins = len(inner_edges) + 1
    ref_counts = np.bincount(ref_bin_idx, minlength=num_bins)
    cur_counts = np.bincount(cur_bin_idx, minlength=num_bins)
    psi = compute_psi_from_proportions(ref_counts, cur_counts, epsilon=epsilon)
    return psi, [round(float(e), 6) for e in edges]


def compute_psi_binary(
    reference: np.ndarray,
    current: np.ndarray,
    *,
    epsilon: float = DEFAULT_EPSILON,
) -> float:
    """Compute two-bin PSI for {0, 1} indicator features."""
    ref = np.asarray(reference, dtype=np.float64)
    cur = np.asarray(current, dtype=np.float64)
    ref_pos = float(np.sum(ref > 0.5))
    cur_pos = float(np.sum(cur > 0.5))
    ref_counts = np.array([len(ref) - ref_pos, ref_pos], dtype=np.float64)
    cur_counts = np.array([len(cur) - cur_pos, cur_pos], dtype=np.float64)
    return compute_psi_from_proportions(ref_counts, cur_counts, epsilon=epsilon)


def _kolmogorov_survival(lam: float) -> float:
    """Asymptotic two-sided Kolmogorov distribution survival function Q_KS(lambda)."""
    if lam <= 0.0:
        return 1.0
    total = 0.0
    for k in range(1, 101):
        term = math.exp(-2.0 * (k * k) * (lam * lam))
        total += term if (k % 2 == 1) else -term
        if term < 1e-12:
            break
    return float(max(0.0, min(1.0, 2.0 * total)))


def compute_ks_2samp(reference: np.ndarray, current: np.ndarray) -> tuple[float, float]:
    """Compute pure-NumPy two-sample KS statistic and asymptotic p-value."""
    ref = np.sort(np.asarray(reference, dtype=np.float64))
    cur = np.sort(np.asarray(current, dtype=np.float64))
    n_ref = len(ref)
    n_cur = len(cur)
    if n_ref == 0 or n_cur == 0:
        return 0.0, 1.0

    combined = np.concatenate([ref, cur])
    cdf_ref = np.searchsorted(ref, combined, side="right") / n_ref
    cdf_cur = np.searchsorted(cur, combined, side="right") / n_cur
    statistic = float(np.max(np.abs(cdf_ref - cdf_cur)))

    n_eff = (n_ref * n_cur) / (n_ref + n_cur)
    sqrt_ne = math.sqrt(n_eff)
    # Stephens finite-sample adjustment matches scipy asymptotic behavior closely.
    lam = (sqrt_ne + 0.12 + 0.11 / sqrt_ne) * statistic
    p_value = _kolmogorov_survival(lam)
    return statistic, p_value


def compute_ece_10bin(y_true: np.ndarray, y_prob: np.ndarray) -> tuple[float, list[dict[str, float]]]:
    """Compute 10-bin Expected Calibration Error and reliability bin summary."""
    y_true = np.asarray(y_true, dtype=np.float64)
    y_prob = np.clip(np.asarray(y_prob, dtype=np.float64), 1e-6, 1.0 - 1e-6)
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


def compute_outcome_metrics(
    y_true: np.ndarray,
    y_prob: np.ndarray,
    *,
    baseline_metrics: dict[str, float] | None = None,
    cal_degradation_tol: float = DEFAULT_CAL_DEGRADATION_TOL,
) -> dict[str, Any]:
    """Compute log-loss, Brier score, 10-bin ECE, and optional baseline deltas."""
    y_t = np.asarray(y_true, dtype=np.int32)
    y_p = np.clip(np.asarray(y_prob, dtype=np.float64), 1e-6, 1.0 - 1e-6)
    log_loss_val = float(-np.mean(y_t * np.log(y_p) + (1 - y_t) * np.log(1.0 - y_p)))
    brier_val = float(np.mean((y_p - y_t) ** 2))
    ece_val, bins = compute_ece_10bin(y_t, y_p)

    metrics: dict[str, Any] = {
        "sample_count": int(len(y_t)),
        "log_loss": round(log_loss_val, 6),
        "brier_score": round(brier_val, 6),
        "ece_10bin": round(ece_val, 6),
        "positive_rate": round(float(y_t.mean()), 6),
        "mean_predicted_prob": round(float(y_p.mean()), 6),
        "calibration_bins": bins,
        "status": "ok",
    }

    if baseline_metrics:
        deltas: dict[str, float] = {}
        for key, current_val in (
            ("log_loss", log_loss_val),
            ("brier_score", brier_val),
            ("ece_10bin", ece_val),
        ):
            if key in baseline_metrics:
                deltas[f"delta_{key}"] = round(current_val - float(baseline_metrics[key]), 6)
        metrics["deltas"] = deltas
        if (
            deltas.get("delta_ece_10bin", 0.0) > cal_degradation_tol
            or deltas.get("delta_log_loss", 0.0) > cal_degradation_tol * 2.0
            or deltas.get("delta_brier_score", 0.0) > cal_degradation_tol
        ):
            metrics["status"] = "drift"
        elif (
            deltas.get("delta_ece_10bin", 0.0) > cal_degradation_tol * 0.5
            or deltas.get("delta_log_loss", 0.0) > cal_degradation_tol
            or deltas.get("delta_brier_score", 0.0) > cal_degradation_tol * 0.5
        ):
            metrics["status"] = "warning"
    return metrics


def _feature_status(
    *,
    psi: float,
    ks_stat: float | None,
    ks_p: float | None,
    psi_warning: float,
    psi_drift: float,
    ks_stat_threshold: float,
    ks_alpha: float,
) -> str:
    if psi >= psi_drift:
        return "drift"
    # Pair p-value with effect size so large-N samples do not false-alarm on sub-meter shifts.
    ks_triggered = (
        ks_stat is not None
        and ks_p is not None
        and ks_stat >= ks_stat_threshold
        and ks_p < ks_alpha
    )
    if psi >= psi_warning or ks_triggered:
        return "warning"
    return "ok"


def _summary_stats(values: np.ndarray) -> dict[str, float]:
    return {
        "mean": round(float(np.mean(values)), 5),
        "std": round(float(np.std(values)), 5),
        "p50": round(float(np.quantile(values, 0.50)), 5),
        "p90": round(float(np.quantile(values, 0.90)), 5),
    }


def _merge_status(statuses: list[str]) -> str:
    if "drift" in statuses:
        return "drift"
    if "warning" in statuses:
        return "warning"
    return "ok"


def build_drift_report(
    reference_features: np.ndarray,
    current_features: np.ndarray,
    *,
    feature_names: tuple[str, ...] = FEATURE_NAMES,
    reference_label: str = "reference",
    current_label: str = "current",
    y_true: np.ndarray | None = None,
    y_prob: np.ndarray | None = None,
    baseline_metrics: dict[str, float] | None = None,
    psi_warning: float = DEFAULT_PSI_WARNING,
    psi_drift: float = DEFAULT_PSI_DRIFT,
    ks_stat_threshold: float = DEFAULT_KS_STAT_THRESHOLD,
    ks_alpha: float = DEFAULT_KS_ALPHA,
    min_samples: int = DEFAULT_MIN_SAMPLES,
    n_bins: int = DEFAULT_NUM_BINS,
    epsilon: float = DEFAULT_EPSILON,
) -> dict[str, Any]:
    """Build a structured JSON-serializable feature and calibration drift report."""
    ref = np.asarray(reference_features, dtype=np.float64)
    cur = np.asarray(current_features, dtype=np.float64)
    if ref.ndim != 2 or cur.ndim != 2:
        raise ValueError("Feature matrices must be 2D arrays.")
    if ref.shape[1] != len(feature_names) or cur.shape[1] != len(feature_names):
        raise ValueError(
            f"Expected {len(feature_names)} feature columns, got ref={ref.shape[1]}, cur={cur.shape[1]}."
        )

    thresholds = {
        "psi_warning": psi_warning,
        "psi_drift": psi_drift,
        "ks_stat_threshold": ks_stat_threshold,
        "ks_alpha": ks_alpha,
        "min_samples": min_samples,
        "n_bins": n_bins,
        "epsilon": epsilon,
    }

    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "reference_label": reference_label,
        "current_label": current_label,
        "reference_count": int(ref.shape[0]),
        "current_count": int(cur.shape[0]),
        "thresholds": thresholds,
        "features": [],
        "calibration": None,
        "status": "insufficient_data",
    }

    if cur.shape[0] < min_samples or ref.shape[0] == 0:
        return report

    feature_records: list[dict[str, Any]] = []
    statuses: list[str] = []
    for idx, name in enumerate(feature_names):
        ref_col = ref[:, idx]
        cur_col = cur[:, idx]
        is_binary = name in BINARY_FEATURES
        if is_binary:
            psi = compute_psi_binary(ref_col, cur_col, epsilon=epsilon)
            ks_stat, ks_p = None, None
            ref_rate = float(np.mean(ref_col > 0.5))
            cur_rate = float(np.mean(cur_col > 0.5))
            record: dict[str, Any] = {
                "name": name,
                "kind": "binary",
                "is_key": name in KEY_FEATURES,
                "psi": round(psi, 6),
                "ks_statistic": None,
                "ks_p_value": None,
                "reference_rate": round(ref_rate, 5),
                "current_rate": round(cur_rate, 5),
                "rate_delta": round(cur_rate - ref_rate, 5),
            }
        else:
            psi, edges = compute_psi_continuous(ref_col, cur_col, n_bins=n_bins, epsilon=epsilon)
            ks_stat, ks_p = compute_ks_2samp(ref_col, cur_col)
            record = {
                "name": name,
                "kind": "continuous",
                "is_key": name in KEY_FEATURES,
                "psi": round(psi, 6),
                "ks_statistic": round(ks_stat, 6),
                "ks_p_value": float(f"{ks_p:.6g}"),
                "reference_stats": _summary_stats(ref_col),
                "current_stats": _summary_stats(cur_col),
                "bin_edges": edges,
            }

        status = _feature_status(
            psi=psi,
            ks_stat=ks_stat,
            ks_p=ks_p,
            psi_warning=psi_warning,
            psi_drift=psi_drift,
            ks_stat_threshold=ks_stat_threshold,
            ks_alpha=ks_alpha,
        )
        record["status"] = status
        statuses.append(status)
        feature_records.append(record)

    report["features"] = feature_records
    if y_true is not None and y_prob is not None:
        cal = compute_outcome_metrics(y_true, y_prob, baseline_metrics=baseline_metrics)
        report["calibration"] = cal
        statuses.append(cal["status"])

    report["status"] = _merge_status(statuses)
    return report


def _render_reliability_svg(bins: list[dict[str, float]]) -> str:
    size = 280
    pad = 36
    plot = size - 2 * pad

    def _xy(px: float, py: float) -> tuple[float, float]:
        return pad + px * plot, size - pad - py * plot

    x0, y0 = _xy(0.0, 0.0)
    x1, y1 = _xy(1.0, 1.0)
    parts = [
        f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" aria-label="Reliability diagram">',
        f'<rect x="{pad}" y="{pad}" width="{plot}" height="{plot}" fill="#f8fafc" stroke="#cbd5e1"/>',
        f'<line x1="{x0:.1f}" y1="{y0:.1f}" x2="{x1:.1f}" y2="{y1:.1f}" stroke="#94a3b8" stroke-dasharray="4 4"/>',
    ]
    pts: list[str] = []
    for row in bins:
        cx, cy = _xy(float(row["mean_predicted"]), float(row["mean_observed"]))
        pts.append(f"{cx:.1f},{cy:.1f}")
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.5" fill="#0f766e"/>')
    if len(pts) >= 2:
        parts.append(f'<polyline fill="none" stroke="#0f766e" stroke-width="2" points="{" ".join(pts)}"/>')
    parts.append(f'<text x="{size / 2}" y="{size - 8}" text-anchor="middle" font-size="11" fill="#475569">Mean predicted</text>')
    parts.append(f'<text x="12" y="{size / 2}" text-anchor="middle" font-size="11" fill="#475569" transform="rotate(-90 12 {size / 2})">Observed rate</text>')
    parts.append("</svg>")
    return "".join(parts)


def render_html_report(report: dict[str, Any]) -> str:
    """Render a self-contained HTML drift report with zero external assets."""
    status = str(report["status"])
    badge_color = {
        "ok": "#0f766e",
        "warning": "#b45309",
        "drift": "#b91c1c",
        "insufficient_data": "#475569",
    }.get(status, "#475569")

    def _row_html(feat: dict[str, Any]) -> str:
        name = html.escape(str(feat["name"]))
        kind = html.escape(str(feat["kind"]))
        psi = float(feat["psi"])
        bar_w = min(100.0, (psi / 0.40) * 100.0)
        f_status = html.escape(str(feat["status"]))
        ks_text = (
            f"{feat['ks_statistic']:.4f} (p={feat['ks_p_value']:.3g})"
            if feat["ks_statistic"] is not None
            else "—"
        )
        if feat["kind"] == "binary":
            summary = f"{feat['reference_rate']:.3f} → {feat['current_rate']:.3f} (Δ {feat['rate_delta']:+.3f})"
        else:
            ref_m = feat["reference_stats"]["mean"]
            cur_m = feat["current_stats"]["mean"]
            summary = f"mean {ref_m:.2f} → {cur_m:.2f}"
        return (
            f"<tr>"
            f"<td><strong>{name}</strong></td>"
            f"<td>{kind}</td>"
            f"<td>{psi:.4f} <div class='bar'><span style='width:{bar_w:.1f}%'></span></div></td>"
            f"<td>{ks_text}</td>"
            f"<td>{summary}</td>"
            f"<td class='st-{f_status}'>{f_status}</td>"
            f"</tr>"
        )

    features = report.get("features") or []
    key_rows = "".join(_row_html(f) for f in features if f.get("is_key"))
    all_rows = "".join(_row_html(f) for f in features)

    cal_html = "<p>No ground-truth labels/probabilities supplied for calibration drift.</p>"
    cal = report.get("calibration")
    if cal:
        svg = _render_reliability_svg(cal.get("calibration_bins") or [])
        cal_html = (
            f"<div class='cal-grid'>"
            f"<div>{svg}</div>"
            f"<div>"
            f"<p><strong>Status:</strong> {html.escape(str(cal['status']))}</p>"
            f"<p><strong>Log-loss:</strong> {cal['log_loss']:.5f}</p>"
            f"<p><strong>Brier score:</strong> {cal['brier_score']:.5f}</p>"
            f"<p><strong>ECE (10-bin):</strong> {cal['ece_10bin']:.5f}</p>"
            f"<p><strong>Positive rate / Mean pred:</strong> {cal['positive_rate']:.4f} / {cal['mean_predicted_prob']:.4f}</p>"
            f"</div></div>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>xPass Drift Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 24px; color: #0f172a; background: #fff; }}
  h1, h2 {{ margin: 0 0 8px; }}
  .meta {{ color: #475569; margin-bottom: 18px; font-size: 14px; }}
  .badge {{ display: inline-block; padding: 3px 10px; border-radius: 999px; color: #fff; font-weight: 600; background: {badge_color}; text-transform: uppercase; font-size: 12px; }}
  table {{ width: 100%; border-collapse: collapse; margin: 12px 0 24px; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #e2e8f0; padding: 8px 10px; text-align: left; }}
  th {{ background: #f8fafc; font-weight: 600; }}
  .bar {{ display: inline-block; width: 72px; height: 6px; background: #e2e8f0; border-radius: 3px; vertical-align: middle; margin-left: 6px; }}
  .bar span {{ display: block; height: 100%; background: #0f766e; border-radius: 3px; }}
  .st-ok {{ color: #0f766e; font-weight: 600; }}
  .st-warning {{ color: #b45309; font-weight: 600; }}
  .st-drift {{ color: #b91c1c; font-weight: 600; }}
  .cal-grid {{ display: flex; gap: 24px; align-items: center; flex-wrap: wrap; }}
</style>
</head>
<body>
  <h1>xPass Drift Report <span class="badge">{html.escape(status)}</span></h1>
  <div class="meta">
    Generated: {html.escape(str(report["generated_at"]))} |
    Schema: {html.escape(str(report["feature_schema_version"]))} |
    Reference: {html.escape(str(report["reference_label"]))} ({report["reference_count"]:,} passes) |
    Current: {html.escape(str(report["current_label"]))} ({report["current_count"]:,} passes)
  </div>
  <h2>Key Interpretability Features</h2>
  <table><thead><tr><th>Feature</th><th>Kind</th><th>PSI</th><th>KS D (p)</th><th>Shift</th><th>Status</th></tr></thead><tbody>{key_rows}</tbody></table>
  <h2>Outcome &amp; Calibration Drift</h2>
  {cal_html}
  <h2>All Features ({len(features)})</h2>
  <table><thead><tr><th>Feature</th><th>Kind</th><th>PSI</th><th>KS D (p)</th><th>Shift</th><th>Status</th></tr></thead><tbody>{all_rows}</tbody></table>
</body>
</html>
"""


def _load_parquet_matrix(
    parquet_path: Path,
    *,
    manifest_path: Path | None = None,
    prob_column: str | None = None,
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    import pandas as pd

    if manifest_path is not None:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_sha = manifest.get("parquet_sha256")
        if expected_sha and file_sha256(parquet_path) != expected_sha:
            raise ValueError(f"SHA-256 mismatch for {parquet_path} against {manifest_path}")
    df = pd.read_parquet(parquet_path)
    missing = [name for name in FEATURE_NAMES if name not in df.columns]
    if missing:
        raise ValueError(f"Missing required feature columns in {parquet_path}: {missing}")
    features = df[list(FEATURE_NAMES)].to_numpy(dtype=np.float64)
    y_true = df["completed"].to_numpy(dtype=np.int32) if "completed" in df.columns else None
    y_prob = df[prob_column].to_numpy(dtype=np.float64) if (prob_column and prob_column in df.columns) else None
    return features, y_true, y_prob


def _load_competition_from_db(
    competition_id: int,
    season_id: int,
    dsn: str | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    import psycopg
    from psycopg.rows import dict_row

    from data.ingestion.db import resolve_dsn

    rows: list[np.ndarray] = []
    targets: list[int] = []
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        for rec in conn.execute(_COMPETITION_SQL, (competition_id, season_id)):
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
    if not rows:
        raise ValueError(f"No eligible passes found for competition={competition_id}, season={season_id}.")
    return np.vstack(rows).astype(np.float64), np.asarray(targets, dtype=np.int32)


def _exit_code_for_status(status: str, *, fail_on_warning: bool) -> int:
    if status == "drift":
        return 1
    if status == "warning" and fail_on_warning:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference-parquet", type=Path, required=True)
    parser.add_argument("--reference-manifest", type=Path, default=None)
    parser.add_argument("--current-parquet", type=Path, default=None)
    parser.add_argument("--current-db", action="store_true", help="Load current slice from PostgreSQL.")
    parser.add_argument("--competition-id", type=int, default=43)
    parser.add_argument("--season-id", type=int, default=106)
    parser.add_argument("--dsn", default=None)
    parser.add_argument("--prob-column", default="predicted_prob")
    parser.add_argument("--baseline-metrics-json", type=Path, default=None)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--output-html", type=Path, default=None)
    parser.add_argument("--psi-warning", type=float, default=DEFAULT_PSI_WARNING)
    parser.add_argument("--psi-drift", type=float, default=DEFAULT_PSI_DRIFT)
    parser.add_argument("--ks-stat-threshold", type=float, default=DEFAULT_KS_STAT_THRESHOLD)
    parser.add_argument("--ks-alpha", type=float, default=DEFAULT_KS_ALPHA)
    parser.add_argument("--min-samples", type=int, default=DEFAULT_MIN_SAMPLES)
    parser.add_argument("--fail-on-warning", action="store_true")
    args = parser.parse_args(argv)

    if bool(args.current_parquet) == bool(args.current_db):
        parser.error("Provide exactly one of --current-parquet or --current-db.")

    try:
        ref_x, _, _ = _load_parquet_matrix(
            args.reference_parquet,
            manifest_path=args.reference_manifest,
        )
        if args.current_parquet is not None:
            cur_x, y_true, y_prob = _load_parquet_matrix(
                args.current_parquet,
                prob_column=args.prob_column,
            )
            current_label = args.current_parquet.name
        else:
            cur_x, y_true = _load_competition_from_db(args.competition_id, args.season_id, args.dsn)
            y_prob = None
            current_label = f"db:comp={args.competition_id},season={args.season_id}"

        baseline_metrics = None
        if args.baseline_metrics_json is not None:
            baseline_metrics = json.loads(args.baseline_metrics_json.read_text(encoding="utf-8"))

        report = build_drift_report(
            ref_x,
            cur_x,
            reference_label=args.reference_parquet.name,
            current_label=current_label,
            y_true=y_true,
            y_prob=y_prob,
            baseline_metrics=baseline_metrics,
            psi_warning=args.psi_warning,
            psi_drift=args.psi_drift,
            ks_stat_threshold=args.ks_stat_threshold,
            ks_alpha=args.ks_alpha,
            min_samples=args.min_samples,
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2

    args.output_json.parent.mkdir(parents=True, exist_ok=True)
    args.output_json.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.output_html is not None:
        args.output_html.parent.mkdir(parents=True, exist_ok=True)
        args.output_html.write_text(render_html_report(report), encoding="utf-8")

    print(
        f"Drift status: {report['status']} | ref={report['reference_count']:,} "
        f"cur={report['current_count']:,} | report={args.output_json}"
    )
    return _exit_code_for_status(report["status"], fail_on_warning=args.fail_on_warning)


if __name__ == "__main__":
    raise SystemExit(main())
