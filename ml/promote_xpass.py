"""Verify ONNX export and atomically promote a registered soccer-xpass version."""

from __future__ import annotations

import argparse
from pathlib import Path

from mlflow import MlflowClient
from mlflow.exceptions import MlflowException

from data.ingestion.db import resolve_env
from ml.xpass_features import MODEL_NAME
from services.xpass_scorer.export_onnx import DEFAULT_MODEL_DIR, export_from_registry


def promote(
    *,
    tracking_uri: str,
    version: str,
    alias: str = "champion",
    output_dir: Path = DEFAULT_MODEL_DIR,
    skip_export: bool = False,
) -> None:
    client = MlflowClient(tracking_uri=tracking_uri)
    # Validate the target version exists before touching any aliases or files.
    client.get_model_version(MODEL_NAME, str(version))

    # Export and verify ONNX parity BEFORE flipping @champion so broken exports never promote.
    if not skip_export:
        export_from_registry(
            tracking_uri=tracking_uri,
            model_name=MODEL_NAME,
            model_version=str(version),
            alias=alias,
            output_dir=output_dir,
        )

    if alias == "champion":
        try:
            current = client.get_model_version_by_alias(MODEL_NAME, "champion")
        except MlflowException as exc:
            # MLflow 2.22 returns INVALID_PARAMETER_VALUE when an alias does not exist yet.
            if exc.error_code not in {"RESOURCE_DOES_NOT_EXIST", "INVALID_PARAMETER_VALUE"}:
                raise
            current = None
        if current is not None and str(current.version) != str(version):
            client.set_registered_model_alias(MODEL_NAME, "previous", current.version)
            print(f"Moved previous @champion (v{current.version}) to @previous")

    client.set_registered_model_alias(MODEL_NAME, alias, str(version))
    print(f"Assigned {MODEL_NAME} v{version} -> @{alias}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--alias", default="champion")
    parser.add_argument("--tracking-uri", default=resolve_env("MLFLOW_TRACKING_URI", "http://127.0.0.1:5000"))
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--skip-export", action="store_true")
    args = parser.parse_args()
    promote(
        tracking_uri=args.tracking_uri,
        version=args.version,
        alias=args.alias,
        output_dir=args.output,
        skip_export=args.skip_export,
    )
