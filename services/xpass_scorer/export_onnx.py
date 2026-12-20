"""Export a registered soccer-xpass model from MLflow Registry to ONNX."""

from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np

from ml.xpass_features import (
    DIFFICULTY_BANDS,
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    MODEL_NAME,
    derive_feature_vector,
    extract_positive_probs,
    file_sha256,
)

logger = logging.getLogger(__name__)
DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "artifacts"
ONNX_FILENAME = "model.onnx"
MANIFEST_FILENAME = "manifest.json"
PARITY_ATOL = 1e-5


def _parity_probe_matrix() -> np.ndarray:
    """Deterministic grid of passes covering edges, box entries, crosses, and heights."""
    starts = [(10, 40), (30, 15), (60, 40), (75, 25), (90, 70), (105, 35)]
    ends = [(25, 42), (55, 65), (85, 40), (105, 40), (112, 32), (116, 48)]
    rows = []
    for sx, sy in starts:
        for ex, ey in ends:
            if sx == ex and sy == ey:
                continue
            for pressure, height, cross in (
                (False, "Ground Pass", False),
                (True, "Low Pass", False),
                (True, "High Pass", True),
            ):
                rows.append(
                    derive_feature_vector(
                        start_x=float(sx),
                        start_y=float(sy),
                        end_x=float(ex),
                        end_y=float(ey),
                        under_pressure=pressure,
                        height_name=height,
                        is_cross=cross,
                    )
                )
    return np.vstack(rows).astype(np.float32)


def _convert_estimator_to_onnx(estimator: Any, feature_count: int) -> bytes:
    target = estimator.steps[-1][1] if hasattr(estimator, "steps") and estimator.steps else estimator
    if target.__class__.__module__.startswith("lightgbm"):
        import onnxmltools
        from onnxmltools.convert.common.data_types import FloatTensorType as OnnxFloatTensorType

        onnx_model = onnxmltools.convert_lightgbm(
            estimator,
            initial_types=[("features", OnnxFloatTensorType([None, feature_count]))],
            target_opset=15,
            zipmap=False,
        )
        return onnx_model.SerializeToString()

    from skl2onnx import convert_sklearn
    from skl2onnx.common.data_types import FloatTensorType as SklFloatTensorType

    # Apply zipmap=False directly on the final classifier step inside sklearn Pipelines.
    onnx_model = convert_sklearn(
        estimator,
        initial_types=[("features", SklFloatTensorType([None, feature_count]))],
        target_opset=17,
        options={id(target): {"zipmap": False}},
    )
    return onnx_model.SerializeToString()


def verify_onnx_parity(estimator: Any, onnx_path: Path, probe: np.ndarray, *, atol: float = PARITY_ATOL) -> float:
    import onnxruntime as ort

    expected = np.asarray(estimator.predict_proba(probe)[:, 1], dtype=np.float32)
    session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    outputs = session.run(None, {input_name: probe})
    actual = extract_positive_probs(outputs)
    if actual.shape != expected.shape or not np.isfinite(actual).all():
        raise ValueError(f"ONNX returned invalid output shape/values: {actual.shape}")
    if (actual < 0.0).any() or (actual > 1.0).any():
        raise ValueError("ONNX probabilities fell outside [0, 1].")
    max_diff = float(np.max(np.abs(expected - actual)))
    if max_diff > atol:
        raise ValueError(f"ONNX parity check failed: max_abs_diff={max_diff:.6e} > {atol:.6e}")
    return max_diff


def export_from_registry(
    *,
    tracking_uri: str,
    model_name: str = MODEL_NAME,
    alias: str = "champion",
    model_version: str | None = None,
    output_dir: Path = DEFAULT_MODEL_DIR,
) -> dict[str, Any]:
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    if model_version is not None:
        mv = client.get_model_version(model_name, str(model_version))
        model_uri = f"models:/{model_name}/{mv.version}"
    else:
        mv = client.get_model_version_by_alias(model_name, alias)
        model_uri = f"models:/{model_name}@{alias}"

    run = client.get_run(mv.run_id)
    estimator = mlflow.sklearn.load_model(model_uri)
    onnx_bytes = _convert_estimator_to_onnx(estimator, len(FEATURE_NAMES))

    neutral_length = 15.0
    try:
        schema_path = Path(mlflow.artifacts.download_artifacts(run_id=mv.run_id, artifact_path="feature_schema.json"))
        neutral_length = float(json.loads(schema_path.read_text(encoding="utf-8")).get("neutral_length", 15.0))
    except Exception as exc:
        logger.warning("Could not load feature_schema.json from run %s (%s); defaulting neutral_length=15.0", mv.run_id, exc)

    metrics = {k: round(float(v), 6) for k, v in run.data.metrics.items() if k.startswith("holdout_wc2022_")}

    # Stage and verify in a temp directory before atomically replacing live serving artifacts.
    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as tmp:
        staged_onnx = Path(tmp) / ONNX_FILENAME
        staged_manifest = Path(tmp) / MANIFEST_FILENAME
        staged_onnx.write_bytes(onnx_bytes)

        max_diff = verify_onnx_parity(estimator, staged_onnx, _parity_probe_matrix())
        manifest = {
            "model_name": model_name,
            "model_version": f"{model_name}-v{mv.version}",
            "registry_version": str(mv.version),
            "model_alias": alias,
            "model_family": run.data.params.get("model_family", "unknown"),
            "mlflow_run_id": mv.run_id,
            "feature_schema_version": FEATURE_SCHEMA_VERSION,
            "feature_names": list(FEATURE_NAMES),
            "neutral_length": round(neutral_length, 3),
            "difficulty_bands": list(DIFFICULTY_BANDS),
            "dataset_revision": run.data.params.get("source_commit_sha", "unknown"),
            "wc2022_source_revision": run.data.params.get("wc2022_source_revision", "unknown"),
            "holdout_metrics": metrics,
            "parity_max_abs_diff": max_diff,
            "sha256": {ONNX_FILENAME: file_sha256(staged_onnx)},
        }
        staged_manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

        final_onnx = output_dir / ONNX_FILENAME
        final_manifest = output_dir / MANIFEST_FILENAME
        os.replace(staged_onnx, final_onnx)
        os.replace(staged_manifest, final_manifest)

    with mlflow.start_run(run_id=mv.run_id):
        mlflow.log_artifact(str(final_onnx), artifact_path="onnx_export")
        mlflow.log_artifact(str(final_manifest), artifact_path="onnx_export")
        mlflow.log_metric("onnx_parity_max_abs_diff", max_diff)

    print(
        f"Exported {model_name} v{mv.version} (@{alias}, run={mv.run_id[:8]}) to {final_onnx} "
        f"(parity max_abs_diff={max_diff:.2e})"
    )
    return manifest


if __name__ == "__main__":
    from data.ingestion.db import resolve_env

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tracking-uri", default=resolve_env("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    parser.add_argument("--model-name", default=MODEL_NAME)
    parser.add_argument("--alias", default="champion")
    parser.add_argument("--version", default=None)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_DIR)
    args = parser.parse_args()
    export_from_registry(
        tracking_uri=args.tracking_uri,
        model_name=args.model_name,
        alias=args.alias,
        model_version=args.version,
        output_dir=args.output,
    )
