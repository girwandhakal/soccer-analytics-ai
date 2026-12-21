"""Pure unit and contract tests for xPass ONNX manifest, gateway, and FastAPI proxy."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api import xpass
from backend.services.inference_gateway import BREAKER_STATE
from backend.services.xpass_gateway import XPassAliasNotFound, XPassGateway, XPassUnavailable
from ml.xpass_features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION


def _load_manifest_helper():
    pytest.importorskip("bentoml")
    from services.xpass_scorer.service import load_verified_manifest

    return load_verified_manifest


def _model_info(alias: str) -> dict:
    champion = alias == "champion"
    return {
        "model_name": "soccer-xpass",
        "model_version": f"soccer-xpass-v{4 if champion else 2}",
        "model_alias": alias,
        "mlflow_run_id": f"test-{alias}",
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "dataset_revision": "test-revision",
        "dataset_key": "wc2022" if champion else "external",
        "display_label": "World Cup 2022 (64 matches)" if champion else "External open-data (266 matches)",
        "train_match_count": 64 if champion else 266,
        "train_pass_count": 61895 if champion else 244212,
        "refit_all_matches": champion,
        "model_family": "lightgbm",
        "feature_count": len(FEATURE_NAMES),
        "cv_metrics": {"cv_roc_auc": 0.924, "cv_brier_score": 0.074, "cv_ece_10bin": 0.005},
    }


def _write_manifest(tmp_path: Path, alias: str = "champion", payload: bytes = b"fake-onnx") -> Path:
    tmp_path.mkdir(exist_ok=True)
    onnx_file = tmp_path / "model.onnx"
    onnx_file.write_bytes(payload)
    manifest = {
        **_model_info(alias),
        "registry_version": "4" if alias == "champion" else "2",
        "feature_names": list(FEATURE_NAMES),
        "sha256": {"model.onnx": sha256(payload).hexdigest()},
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return onnx_file


def test_load_verified_manifest_accepts_valid_and_rejects_tampered(tmp_path: Path) -> None:
    load_verified_manifest = _load_manifest_helper()
    onnx_file = _write_manifest(tmp_path)
    loaded = load_verified_manifest(tmp_path)
    assert loaded["model_version"] == "soccer-xpass-v4"

    onnx_file.write_bytes(b"corrupted-onnx")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_verified_manifest(tmp_path)


def test_load_verified_manifest_rejects_schema_mismatch(tmp_path: Path) -> None:
    load_verified_manifest = _load_manifest_helper()
    _write_manifest(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    data["feature_names"] = list(reversed(FEATURE_NAMES))
    manifest_path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="feature_names"):
        load_verified_manifest(tmp_path)


def test_discover_aliases_and_verify_each_manifest(tmp_path: Path, monkeypatch) -> None:
    pytest.importorskip("bentoml")
    from services.xpass_scorer.service import _ready_payload, load_alias_manifests

    _write_manifest(tmp_path / "champion")
    challenger = _write_manifest(tmp_path / "challenger", "challenger")
    monkeypatch.setenv("XPASS_MODEL_DIR", str(tmp_path))

    ready = _ready_payload()
    assert ready["default_alias"] == ready["model_alias"] == "champion"
    assert ready["models"] == [_model_info("challenger"), _model_info("champion")]

    challenger.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_alias_manifests(tmp_path)

    challenger = _write_manifest(tmp_path / "challenger", "challenger")
    manifest_path = challenger.with_name("manifest.json")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["feature_schema_version"] = "v0"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="schema"):
        load_alias_manifests(tmp_path)


def test_gateway_opens_circuit_without_affecting_encoder_gauge() -> None:
    encoder_before = BREAKER_STATE.labels("tactical_encoder")._value.get()
    gateway = XPassGateway("http://127.0.0.1:9", timeout_ms=50)
    with patch.object(gateway, "_request", side_effect=OSError("down")):
        for _ in range(3):
            with pytest.raises(XPassUnavailable):
                gateway.predict({"start_x": 40, "start_y": 40, "end_x": 60, "end_y": 40})
    assert gateway.breaker.state == "open"
    assert BREAKER_STATE.labels("xpass_scorer")._value.get() == 1
    assert BREAKER_STATE.labels("tactical_encoder")._value.get() == encoder_before
    with pytest.raises(XPassUnavailable, match="circuit breaker"):
        gateway.predict({"start_x": 40, "start_y": 40, "end_x": 60, "end_y": 40})


def test_gateway_validates_alias_and_rejects_bool_probability() -> None:
    gateway = XPassGateway("http://127.0.0.1:9", timeout_ms=50, expected_alias="champion")
    with patch.object(gateway, "_request", return_value={"probability": 0.7, "model_alias": "champion"}):
        with pytest.raises(XPassUnavailable):
            gateway.predict({"model_alias": "challenger"})

    with patch.object(gateway, "_request", return_value={"probability": 0.7, "model_alias": "challenger"}):
        assert gateway.predict({"model_alias": "challenger"})["model_alias"] == "challenger"

    with patch.object(gateway, "_request", return_value={"probability": True, "model_alias": "champion"}):
        with pytest.raises(XPassUnavailable):
            gateway.predict({"start_x": 40, "start_y": 40, "end_x": 60, "end_y": 40})

    with patch.object(
        gateway,
        "_request",
        return_value={"status": "ready", "model_alias": "staging", "model_version": "soccer-xpass-v1"},
    ):
        assert gateway.readiness()["ready"] is False


def test_unknown_alias_keeps_circuit_closed_and_returns_404() -> None:
    gateway = XPassGateway("http://127.0.0.1:9")
    app = FastAPI()
    app.include_router(xpass.router)
    client = TestClient(app)
    upstream_error = HTTPError("http://127.0.0.1:9/v1/predict", 404, "Not Found", {}, None)
    body = {"start_x": 40, "start_y": 40, "end_x": 60, "end_y": 40, "model_alias": "missing"}
    with (
        patch.object(gateway, "_request", side_effect=upstream_error),
        patch("backend.api.xpass.get_xpass_gateway", return_value=gateway),
    ):
        with pytest.raises(XPassAliasNotFound, match="missing"):
            gateway.predict(body)
        for _ in range(3):
            assert client.post("/api/v1/xpass/predict", json=body).status_code == 404
            assert gateway.breaker.state == "closed"

        assert client.post("/api/v1/xpass/predict", json={**body, "model_alias": "Bad alias!"}).status_code == 422


def test_fastapi_xpass_model_catalog_and_offline() -> None:
    gateway = XPassGateway("http://127.0.0.1:9")
    app = FastAPI()
    app.include_router(xpass.router)
    client = TestClient(app)
    catalog = {"default_alias": "champion", "models": [_model_info("champion"), _model_info("challenger")]}

    with patch("backend.api.xpass.get_xpass_gateway", return_value=gateway):
        with patch.object(gateway, "_request", return_value={"status": "ready", **catalog}) as request:
            response = client.get("/api/v1/xpass/models")
            assert response.status_code == 200
            assert response.json() == catalog
            request.assert_called_once_with("/readyz")

        with patch.object(gateway, "_request", side_effect=OSError("offline")):
            assert client.get("/api/v1/xpass/models").status_code == 503


def test_fastapi_xpass_predict_happy_path_and_validation() -> None:
    sample_response = {
        "probability": 0.6123,
        "difficulty_band": "Medium",
        "derived_features": {"length": 34.176},
        "contributions": [
            {"feature": "length", "label": "Distance (34.2 yd)", "value": 34.2, "delta": -0.14}
        ],
        "model_name": "soccer-xpass",
        "model_version": "soccer-xpass-v2",
        "model_alias": "champion",
        "mlflow_run_id": "deadbeef1234",
        "feature_schema_version": "v1",
        "dataset_revision": "4b73468f",
        "elapsed_ms": 4.2,
    }
    app = FastAPI()
    app.include_router(xpass.router)
    client = TestClient(app)

    class _FakeGateway:
        def predict(self, body: dict) -> dict:
            assert body["start_x"] == 72.0
            return sample_response

    with patch("backend.api.xpass.get_xpass_gateway", return_value=_FakeGateway()):
        resp = client.post(
            "/api/v1/xpass/predict",
            json={
                "start_x": 72,
                "start_y": 34,
                "end_x": 104,
                "end_y": 46,
                "under_pressure": True,
                "height_name": "Low Pass",
                "is_cross": False,
            },
        )
    assert resp.status_code == 200
    assert resp.json()["probability"] == 0.6123
    assert resp.json()["model_alias"] == "champion"

    bad = client.post(
        "/api/v1/xpass/predict",
        json={"start_x": 130, "start_y": 40, "end_x": 60, "end_y": 40},
    )
    assert bad.status_code == 422

    class _DownGateway:
        def predict(self, _body: dict) -> dict:
            raise XPassUnavailable("xPass scorer unavailable.")

    with patch("backend.api.xpass.get_xpass_gateway", return_value=_DownGateway()):
        down = client.post(
            "/api/v1/xpass/predict",
            json={"start_x": 60, "start_y": 40, "end_x": 80, "end_y": 40},
        )
    assert down.status_code == 503
