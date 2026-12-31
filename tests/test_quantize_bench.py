"""Unit tests for ONNX quantization benchmark helpers and manifest validation."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from evaluation.benchmarks.quantize_bench import (
    _compute_retrieval_delta,
    compute_embedding_parity,
    evaluate_go_no_go,
    format_markdown_report,
)
from services.tactical_encoder.export_onnx import (
    DIMENSION,
    INT8_MODEL_VERSION,
    MODEL_NAME,
    MODEL_REVISION,
    MODEL_VERSION,
    sha256,
    verify_manifest,
)


def _write_fake_manifest(directory: Path, model_version: str = MODEL_VERSION) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    onnx_file = directory / "model.onnx"
    onnx_file.write_bytes(b"fake-onnx-payload")
    manifest = {
        "model_name": MODEL_NAME,
        "model_revision": MODEL_REVISION,
        "model_version": model_version,
        "dimension": DIMENSION,
        "sha256": {"model.onnx": sha256(onnx_file)},
    }
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_verify_manifest_accepts_fp32_and_int8(tmp_path: Path):
    fp32_dir = tmp_path / "fp32"
    int8_dir = tmp_path / "int8"
    _write_fake_manifest(fp32_dir, MODEL_VERSION)
    _write_fake_manifest(int8_dir, INT8_MODEL_VERSION)

    assert verify_manifest(fp32_dir, expected_version=MODEL_VERSION)["model_version"] == MODEL_VERSION
    assert verify_manifest(int8_dir, expected_version=INT8_MODEL_VERSION)["model_version"] == INT8_MODEL_VERSION


def test_verify_manifest_rejects_checksum_mismatch(tmp_path: Path):
    _write_fake_manifest(tmp_path, MODEL_VERSION)
    (tmp_path / "model.onnx").write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_manifest(tmp_path, expected_version=MODEL_VERSION)


def test_verify_manifest_rejects_unknown_version(tmp_path: Path):
    _write_fake_manifest(tmp_path, "unknown-v99")
    with pytest.raises(ValueError, match="Unsupported encoder model version"):
        verify_manifest(tmp_path)


def test_compute_embedding_parity_identical_and_perturbed():
    rng = np.random.default_rng(7)
    base = rng.normal(size=(16, DIMENSION)).astype(np.float32)

    identical = compute_embedding_parity(base, base)
    assert identical["cosine_mean"] == pytest.approx(1.0)
    assert identical["cosine_min"] == pytest.approx(1.0)
    assert identical["max_abs_diff"] == pytest.approx(0.0)

    noisy = base + rng.normal(scale=0.05, size=base.shape).astype(np.float32)
    perturbed = compute_embedding_parity(base, noisy)
    assert 0.99 < perturbed["cosine_mean"] < 1.0
    assert perturbed["max_abs_diff"] > 0.0


def test_go_no_go_pass_and_fail_branches():
    parity_ok = {"cosine_mean": 0.995, "cosine_p5": 0.985, "cosine_min": 0.97}
    delta_ok = _compute_retrieval_delta(
        {"recall_at_5": 0.88, "mrr_at_10": 0.74, "filter_compliance": 1.0},
        {"recall_at_5": 0.87, "mrr_at_10": 0.73, "filter_compliance": 1.0},
    )
    passed = evaluate_go_no_go(size_ratio=3.6, p95_speedup=1.6, parity=parity_ok, retrieval_delta=delta_ok)
    assert passed["eligible_for_default"] is True
    assert passed["failing_checks"] == []

    delta_bad = _compute_retrieval_delta(
        {"recall_at_5": 0.88, "mrr_at_10": 0.74, "filter_compliance": 1.0},
        {"recall_at_5": 0.80, "mrr_at_10": 0.73, "filter_compliance": 0.95},
    )
    failed = evaluate_go_no_go(size_ratio=2.1, p95_speedup=1.1, parity=parity_ok, retrieval_delta=delta_bad)
    assert failed["eligible_for_default"] is False
    assert set(failed["failing_checks"]) == {"size_ratio", "p95_speedup", "recall_at_5_drop", "filter_compliance"}


def test_format_markdown_report_contains_sections():
    report = {
        "timestamp_utc": "2026-12-31T00:00:00+00:00",
        "environment": {"platform": "test", "cpu_count": 4, "intra_op_num_threads": 4},
        "artifact_sizes": {"fp32_onnx_mib": 127.0, "int8_onnx_mib": 32.5, "fp32_dir_mib": 128.0, "int8_dir_mib": 33.5, "size_ratio": 3.91},
        "memory_mib": {"fp32_rss_mib": 410.0, "int8_rss_mib": 220.0},
        "latency": {
            "fp32": {"1": {"p50_ms": 12.0, "p95_ms": 15.0, "p99_ms": 18.0, "texts_per_sec": 80.0}},
            "int8": {"1": {"p50_ms": 6.0, "p95_ms": 8.0, "p99_ms": 10.0, "texts_per_sec": 150.0}},
        },
        "embedding_parity": {"samples": 42, "cosine_mean": 0.996, "cosine_p5": 0.991, "cosine_min": 0.985, "max_abs_diff": 0.02, "mean_abs_diff": 0.004},
        "retrieval_delta": None,
        "go_no_go": evaluate_go_no_go(size_ratio=3.91, p95_speedup=1.875, parity={"cosine_mean": 0.996, "cosine_p5": 0.991}),
    }
    md = format_markdown_report(report)
    assert "PASS (eligible)" in md
    assert "3.91x smaller" in md
    assert "Embedding Parity" in md


def test_extract_k6_metrics_handles_flat_and_nested_formats():
    from evaluation.benchmarks.load.run_load_bench import _extract_k6_metrics

    flat = {
        "metrics": {
            "http_req_duration": {"med": 5.2, "p(95)": 8.9, "p(99)": 12.1, "avg": 5.8, "max": 20.0},
            "http_reqs": {"rate": 195.4, "count": 2931},
            "http_req_failed": {"value": 0.001},
            "checks": {"passes": 2928, "fails": 3, "value": 0.99898},
        }
    }
    parsed_flat = _extract_k6_metrics(flat)
    assert parsed_flat["p50_ms"] == 5.2
    assert parsed_flat["p95_ms"] == 8.9
    assert parsed_flat["p99_ms"] == 12.1
    assert parsed_flat["rps"] == 195.4
    assert parsed_flat["total_requests"] == 2931
    assert parsed_flat["error_rate"] == 0.001

    nested = {
        "metrics": {
            "http_req_duration": {"values": {"med": 3.0, "p(95)": 6.0, "p(99)": 9.0, "avg": 3.5, "max": 11.0}},
            "http_reqs": {"values": {"rate": 250.0, "count": 3750}},
            "http_req_failed": {"values": {"rate": 0.0}},
            "checks": {"values": {"rate": 1.0}},
        }
    }
    parsed_nested = _extract_k6_metrics(nested)
    assert parsed_nested["p50_ms"] == 3.0
    assert parsed_nested["p99_ms"] == 9.0
    assert parsed_nested["total_requests"] == 3750

