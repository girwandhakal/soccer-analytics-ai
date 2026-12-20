"""BentoML HTTP API for live ONNX xPass pass-completion inference."""

from __future__ import annotations

import json
import os
from pathlib import Path
from time import perf_counter
from typing import Literal

import bentoml
from bentoml import metrics
import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from ml.xpass_features import (
    FEATURE_NAMES,
    FEATURE_SCHEMA_VERSION,
    build_counterfactual_batch,
    classify_difficulty,
    derive_features_dict,
    extract_positive_probs,
    file_sha256,
    validate_pass_inputs,
)

DEFAULT_MODEL_DIR = Path(__file__).resolve().parent / "artifacts"
ONNX_FILENAME = "model.onnx"
MANIFEST_FILENAME = "manifest.json"

REQUESTS = metrics.Counter("xpass_requests_total", "xPass prediction HTTP requests")
INFERENCE_TIME = metrics.Histogram(
    "xpass_inference_seconds", "ONNX Runtime xPass inference time"
)
PREDICTED_PROB = metrics.Histogram(
    "xpass_predicted_prob",
    "Distribution of served xPass completion probabilities",
    buckets=(0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)


def load_verified_manifest(directory: Path) -> dict:
    manifest_path = directory / MANIFEST_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
        raise ValueError("Unexpected xPass feature_schema_version in manifest.")
    if tuple(manifest.get("feature_names", ())) != FEATURE_NAMES:
        raise ValueError("Unexpected xPass feature_names order in manifest.")
    checksums = manifest.get("sha256") or {}
    if ONNX_FILENAME not in checksums:
        raise ValueError(f"Manifest missing checksum for {ONNX_FILENAME}.")
    for filename, expected_digest in checksums.items():
        if file_sha256(directory / filename) != expected_digest:
            raise ValueError(f"xPass artifact checksum mismatch: {filename}")
    return manifest


class OnnxXPassModel:
    def __init__(self, directory: Path):
        import onnxruntime as ort

        self.manifest = load_verified_manifest(directory)
        self.model_name = str(self.manifest["model_name"])
        self.model_version = str(self.manifest["model_version"])
        self.model_alias = str(self.manifest.get("model_alias", "champion"))
        self.mlflow_run_id = str(self.manifest["mlflow_run_id"])
        self.neutral_length = float(self.manifest.get("neutral_length", 15.0))

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(directory / ONNX_FILENAME),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_name = self.session.get_inputs()[0].name

        warmup_batch, _ = build_counterfactual_batch(
            start_x=60.0,
            start_y=40.0,
            end_x=75.0,
            end_y=42.0,
            under_pressure=False,
            height_name="Ground Pass",
            is_cross=False,
            neutral_length=self.neutral_length,
        )
        warmup_probs = self.predict_batch(warmup_batch)
        if warmup_probs.shape[0] != warmup_batch.shape[0] or not np.isfinite(warmup_probs).all():
            raise ValueError("xPass warmup returned invalid probabilities.")
        if (warmup_probs < 0.0).any() or (warmup_probs > 1.0).any():
            raise ValueError("xPass warmup probabilities fell outside [0, 1].")

    def predict_batch(self, features: np.ndarray) -> np.ndarray:
        outputs = self.session.run(None, {self.input_name: features.astype(np.float32)})
        return extract_positive_probs(outputs)


class PredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_x: float = Field(ge=0.0, le=120.0)
    start_y: float = Field(ge=0.0, le=80.0)
    end_x: float = Field(ge=0.0, le=120.0)
    end_y: float = Field(ge=0.0, le=80.0)
    under_pressure: bool = Field(default=False, strict=True)
    height_name: Literal["Ground Pass", "Low Pass", "High Pass"] = "Ground Pass"
    is_cross: bool = Field(default=False, strict=True)

    @model_validator(mode="after")
    def check_geometry(self) -> PredictRequest:
        validate_pass_inputs(
            start_x=self.start_x,
            start_y=self.start_y,
            end_x=self.end_x,
            end_y=self.end_y,
            height_name=self.height_name,
        )
        return self


class Contribution(BaseModel):
    feature: str
    label: str
    value: float
    delta: float


class PredictResponse(BaseModel):
    probability: float
    difficulty_band: str
    derived_features: dict[str, float]
    contributions: list[Contribution]
    model_name: str
    model_version: str
    model_alias: str
    mlflow_run_id: str
    feature_schema_version: str = FEATURE_SCHEMA_VERSION
    dataset_revision: str
    elapsed_ms: float


def _ready_payload() -> dict[str, str]:
    directory = Path(os.environ.get("XPASS_MODEL_DIR", DEFAULT_MODEL_DIR))
    manifest = load_verified_manifest(directory)
    return {
        "model_name": str(manifest["model_name"]),
        "model_version": str(manifest["model_version"]),
        "model_alias": str(manifest.get("model_alias", "champion")),
        "mlflow_run_id": str(manifest["mlflow_run_id"]),
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_revision": str(manifest.get("dataset_revision", "unknown")),
    }


class JsonProbes(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        if request.method == "GET" and request.url.path == "/healthz" and response.status_code == 200:
            return JSONResponse({"status": "ok"})
        if request.method == "GET" and request.url.path == "/readyz":
            if response.status_code == 200:
                try:
                    return JSONResponse({"status": "ready", **_ready_payload()})
                except (OSError, ValueError):
                    return JSONResponse({"status": "warming_up"}, status_code=503)
            return JSONResponse({"status": "warming_up"}, status_code=response.status_code)
        return response


@bentoml.service(name="xpass-scorer")
class XPassScorer:
    def __init__(self):
        directory = Path(os.environ.get("XPASS_MODEL_DIR", DEFAULT_MODEL_DIR))
        self.model = OnnxXPassModel(directory)

    @bentoml.api(route="/v1/predict", input_spec=PredictRequest)
    async def predict(
        self,
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
        under_pressure: bool = False,
        height_name: str = "Ground Pass",
        is_cross: bool = False,
    ) -> PredictResponse:
        REQUESTS.inc()
        started = perf_counter()

        batch, meta = build_counterfactual_batch(
            start_x=start_x,
            start_y=start_y,
            end_x=end_x,
            end_y=end_y,
            under_pressure=under_pressure,
            height_name=height_name,
            is_cross=is_cross,
            neutral_length=self.model.neutral_length,
        )
        with INFERENCE_TIME.time():
            probs = self.model.predict_batch(batch)

        primary = float(probs[0])
        PREDICTED_PROB.observe(primary)
        contributions = [
            Contribution(
                feature=item["feature"],
                label=item["label"],
                value=float(item["value"]),
                delta=round(primary - float(cf_prob), 4),
            )
            for item, cf_prob in zip(meta, probs[1:], strict=True)
        ]
        contributions.sort(key=lambda c: abs(c.delta), reverse=True)

        return PredictResponse(
            probability=round(primary, 4),
            difficulty_band=classify_difficulty(primary),
            derived_features=derive_features_dict(
                start_x=start_x,
                start_y=start_y,
                end_x=end_x,
                end_y=end_y,
                under_pressure=under_pressure,
                height_name=height_name,
                is_cross=is_cross,
            ),
            contributions=contributions,
            model_name=self.model.model_name,
            model_version=self.model.model_version,
            model_alias=self.model.model_alias,
            mlflow_run_id=self.model.mlflow_run_id,
            dataset_revision=str(self.model.manifest.get("dataset_revision", "unknown")),
            elapsed_ms=round((perf_counter() - started) * 1000.0, 2),
        )


XPassScorer.add_asgi_middleware(JsonProbes)
