"""Benchmark FP32 vs dynamic-INT8 ONNX artifacts for bge-small-en-v1.5."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
from time import perf_counter
from typing import Any

import numpy as np

from services.tactical_encoder.export_onnx import (
    INPUT_NAMES,
    INT8_MODEL_VERSION,
    MAX_TOKENS,
    MODEL_VERSION,
    QUERY_PREFIX,
    verify_manifest,
)

MIN_SIZE_RATIO = 2.5
MIN_P95_SPEEDUP = 1.3
MIN_COSINE_MEAN = 0.990
MIN_COSINE_P5 = 0.975
MAX_RECALL_DROP = 0.02
MAX_MRR_DROP = 0.02
REQUIRED_FILTER_COMPLIANCE = 1.0

DEFAULT_GOLDEN_PATH = Path(__file__).resolve().parent.parent / "tactical_search" / "golden_queries.json"
DEFAULT_CORPUS_TEXTS = [
    "Argentina counter-attack through ball goal in the Final",
    "high press turnover immediate shot after interception goal",
    "cut-back low cross from right byline ending in a goal",
    "corner kick aerial header into crowded penalty area",
    "long diagonal switch from goalkeeper goal kick under pressure",
    "slow patient build-up sideways against compact low block without a shot",
    "quick throw-in combination play into the box goal",
    "indirect free kick diagonal switch into box",
]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return float(np.percentile(np.asarray(values, dtype=np.float64), pct))


def _dir_size_bytes(directory: Path) -> int:
    return sum(path.stat().st_size for path in directory.iterdir() if path.is_file())


def compute_embedding_parity(fp32_vectors: np.ndarray, int8_vectors: np.ndarray) -> dict[str, float]:
    a = np.asarray(fp32_vectors, dtype=np.float64)
    b = np.asarray(int8_vectors, dtype=np.float64)
    if a.shape != b.shape or a.ndim != 2 or a.shape[0] == 0:
        raise ValueError(f"Expected matching non-empty 2D arrays, got {a.shape} and {b.shape}")
    a_norm = a / np.linalg.norm(a, axis=1, keepdims=True)
    b_norm = b / np.linalg.norm(b, axis=1, keepdims=True)
    cosines = np.sum(a_norm * b_norm, axis=1)
    diffs = np.abs(a_norm - b_norm)
    return {
        "samples": int(a.shape[0]),
        "cosine_mean": round(float(np.mean(cosines)), 6),
        "cosine_p5": round(float(np.percentile(cosines, 5)), 6),
        "cosine_min": round(float(np.min(cosines)), 6),
        "max_abs_diff": round(float(np.max(diffs)), 6),
        "mean_abs_diff": round(float(np.mean(diffs)), 6),
    }


def evaluate_go_no_go(
    *,
    size_ratio: float,
    p95_speedup: float,
    parity: dict[str, float],
    retrieval_delta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    checks: dict[str, dict[str, Any]] = {
        "size_ratio": {"value": round(size_ratio, 3), "threshold": f">= {MIN_SIZE_RATIO}", "passed": size_ratio >= MIN_SIZE_RATIO},
        "p95_speedup": {"value": round(p95_speedup, 3), "threshold": f">= {MIN_P95_SPEEDUP}", "passed": p95_speedup >= MIN_P95_SPEEDUP},
        "cosine_mean": {"value": parity["cosine_mean"], "threshold": f">= {MIN_COSINE_MEAN}", "passed": parity["cosine_mean"] >= MIN_COSINE_MEAN},
        "cosine_p5": {"value": parity["cosine_p5"], "threshold": f">= {MIN_COSINE_P5}", "passed": parity["cosine_p5"] >= MIN_COSINE_P5},
    }
    if retrieval_delta is not None:
        recall_drop = float(retrieval_delta["recall_at_5_drop"])
        mrr_drop = float(retrieval_delta["mrr_at_10_drop"])
        filter_comp = float(retrieval_delta["int8_filter_compliance"])
        checks["recall_at_5_drop"] = {
            "value": round(recall_drop, 4),
            "threshold": f"<= {MAX_RECALL_DROP}",
            "passed": recall_drop <= MAX_RECALL_DROP,
        }
        checks["mrr_at_10_drop"] = {
            "value": round(mrr_drop, 4),
            "threshold": f"<= {MAX_MRR_DROP}",
            "passed": mrr_drop <= MAX_MRR_DROP,
        }
        checks["filter_compliance"] = {
            "value": round(filter_comp, 4),
            "threshold": f"== {REQUIRED_FILTER_COMPLIANCE}",
            "passed": filter_comp == REQUIRED_FILTER_COMPLIANCE,
        }
    failing = [name for name, item in checks.items() if not item["passed"]]
    return {
        "eligible_for_default": len(failing) == 0,
        "retrieval_evaluated": retrieval_delta is not None,
        "checks": checks,
        "failing_checks": failing,
    }


def _compute_retrieval_delta(fp32_eval: dict[str, Any], int8_eval: dict[str, Any]) -> dict[str, Any]:
    return {
        "total_cases": int8_eval.get("total_cases"),
        "fp32_recall_at_5": fp32_eval["recall_at_5"],
        "int8_recall_at_5": int8_eval["recall_at_5"],
        "recall_at_5_drop": round(fp32_eval["recall_at_5"] - int8_eval["recall_at_5"], 4),
        "fp32_mrr_at_10": fp32_eval["mrr_at_10"],
        "int8_mrr_at_10": int8_eval["mrr_at_10"],
        "mrr_at_10_drop": round(fp32_eval["mrr_at_10"] - int8_eval["mrr_at_10"], 4),
        "fp32_filter_compliance": fp32_eval["filter_compliance"],
        "int8_filter_compliance": int8_eval["filter_compliance"],
        "fp32_cold_p95_ms": fp32_eval.get("cold_p95_ms"),
        "int8_cold_p95_ms": int8_eval.get("cold_p95_ms"),
        "fp32_warm_p95_ms": fp32_eval.get("warm_p95_ms"),
        "int8_warm_p95_ms": int8_eval.get("warm_p95_ms"),
    }


def _load_corpus(golden_path: Path, corpus_file: Path | None) -> list[str]:
    if corpus_file is not None and corpus_file.is_file():
        lines = [line.strip() for line in corpus_file.read_text(encoding="utf-8").splitlines() if line.strip()]
        if lines:
            return lines
    if golden_path.is_file():
        cases = json.loads(golden_path.read_text(encoding="utf-8"))
        queries = [QUERY_PREFIX + case["query"] for case in cases if case.get("query")]
        if queries:
            return queries
    return [QUERY_PREFIX + text for text in DEFAULT_CORPUS_TEXTS]


def _build_session(directory: Path, intra_threads: int):
    import onnxruntime as ort
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(directory, local_files_only=True)
    options = ort.SessionOptions()
    options.intra_op_num_threads = intra_threads
    session = ort.InferenceSession(
        str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
    )
    return tokenizer, session


def _encode(tokenizer: Any, session: Any, texts: list[str]) -> np.ndarray:
    tokens = tokenizer(texts, padding=True, truncation=True, max_length=MAX_TOKENS, return_tensors="np")
    return session.run(["embeddings"], {name: tokens[name] for name in INPUT_NAMES})[0]


def _measure_rss_mib() -> float:
    try:
        import psutil

        return round(psutil.Process(os.getpid()).memory_info().rss / (1024.0 * 1024.0), 2)
    except ImportError:
        return 0.0


def _benchmark_session(
    tokenizer: Any,
    session: Any,
    corpus: list[str],
    batch_sizes: list[int],
    warmup: int,
    iterations: int,
) -> dict[str, dict[str, float]]:
    results: dict[str, dict[str, float]] = {}
    for batch_size in batch_sizes:
        batch = [corpus[i % len(corpus)] for i in range(batch_size)]
        for _ in range(warmup):
            _encode(tokenizer, session, batch)
        latencies_ms: list[float] = []
        for _ in range(iterations):
            started = perf_counter()
            _encode(tokenizer, session, batch)
            latencies_ms.append((perf_counter() - started) * 1000.0)
        mean_s = (sum(latencies_ms) / len(latencies_ms)) / 1000.0 if latencies_ms else 1.0
        results[str(batch_size)] = {
            "batch_size": batch_size,
            "p50_ms": round(_percentile(latencies_ms, 50), 3),
            "p95_ms": round(_percentile(latencies_ms, 95), 3),
            "p99_ms": round(_percentile(latencies_ms, 99), 3),
            "mean_ms": round(mean_s * 1000.0, 3),
            "texts_per_sec": round(batch_size / mean_s, 2),
        }
    return results


def format_markdown_report(report: dict[str, Any]) -> str:
    sizes = report["artifact_sizes"]
    parity = report["embedding_parity"]
    gate = report["go_no_go"]
    verdict = "PASS (eligible)" if gate["eligible_for_default"] else "FAIL (keep FP32 default)"
    lines = [
        "# FP32 vs. Dynamic INT8 ONNX Benchmark (`BAAI/bge-small-en-v1.5`)",
        "",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **Go/No-Go Verdict:** **{verdict}**",
        f"- **Host:** `{report['environment']['platform']}` ({report['environment']['cpu_count']} CPUs, `intra_op_num_threads={report['environment']['intra_op_num_threads']}`)",
        "",
        "## Artifact Size & Memory",
        "",
        "| Metric | FP32 | INT8 | Ratio / Delta |",
        "|---|---:|---:|---:|",
        f"| `model.onnx` (MiB) | {sizes['fp32_onnx_mib']:.2f} | {sizes['int8_onnx_mib']:.2f} | {sizes['size_ratio']:.2f}x smaller |",
        f"| Directory total (MiB) | {sizes['fp32_dir_mib']:.2f} | {sizes['int8_dir_mib']:.2f} | — |",
        f"| Peak RSS after load (MiB) | {report['memory_mib']['fp32_rss_mib']:.2f} | {report['memory_mib']['int8_rss_mib']:.2f} | — |",
        "",
        "## Inference Latency & Throughput",
        "",
        "| Batch | FP32 p50 (ms) | INT8 p50 (ms) | FP32 p95 (ms) | INT8 p95 (ms) | FP32 p99 (ms) | INT8 p99 (ms) | p95 Speedup | FP32 texts/s | INT8 texts/s |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for key in report["latency"]["fp32"]:
        fp = report["latency"]["fp32"][key]
        i8 = report["latency"]["int8"][key]
        speedup = fp["p95_ms"] / i8["p95_ms"] if i8["p95_ms"] > 0 else 0.0
        lines.append(
            f"| {key} | {fp['p50_ms']:.3f} | {i8['p50_ms']:.3f} | {fp['p95_ms']:.3f} | {i8['p95_ms']:.3f} | "
            f"{fp['p99_ms']:.3f} | {i8['p99_ms']:.3f} | {speedup:.2f}x | {fp['texts_per_sec']:.1f} | {i8['texts_per_sec']:.1f} |"
        )
    lines.extend(
        [
            "",
            "## Embedding Parity (L2-normalized)",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Samples | {parity['samples']} |",
            f"| Cosine mean | {parity['cosine_mean']:.6f} |",
            f"| Cosine p5 | {parity['cosine_p5']:.6f} |",
            f"| Cosine min | {parity['cosine_min']:.6f} |",
            f"| Max abs diff | {parity['max_abs_diff']:.6f} |",
            f"| Mean abs diff | {parity['mean_abs_diff']:.6f} |",
        ]
    )
    if report.get("retrieval_delta"):
        rd = report["retrieval_delta"]
        lines.extend(
            [
                "",
                "## Retrieval Quality Delta",
                "",
                "| Metric | FP32 | INT8 | Delta (FP32 - INT8) |",
                "|---|---:|---:|---:|",
                f"| Recall@5 | {rd['fp32_recall_at_5']:.4f} | {rd['int8_recall_at_5']:.4f} | {rd['recall_at_5_drop']:.4f} |",
                f"| MRR@10 | {rd['fp32_mrr_at_10']:.4f} | {rd['int8_mrr_at_10']:.4f} | {rd['mrr_at_10_drop']:.4f} |",
                f"| Filter Compliance | {rd['fp32_filter_compliance']:.4f} | {rd['int8_filter_compliance']:.4f} | — |",
            ]
        )
    lines.extend(["", "## Go/No-Go Checks", "", "| Check | Value | Threshold | Passed |", "|---|---:|---|---|"])
    for name, check in gate["checks"].items():
        lines.append(f"| `{name}` | {check['value']} | `{check['threshold']}` | {'PASS' if check['passed'] else 'FAIL'} |")
    return "\n".join(lines) + "\n"


def run_benchmark(
    fp32_dir: Path,
    int8_dir: Path,
    *,
    corpus: list[str],
    batch_sizes: list[int],
    warmup: int,
    iterations: int,
    intra_threads: int,
    retrieval_delta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fp32_manifest = verify_manifest(fp32_dir, expected_version=MODEL_VERSION)
    int8_manifest = verify_manifest(int8_dir, expected_version=INT8_MODEL_VERSION)

    fp32_onnx_bytes = (fp32_dir / "model.onnx").stat().st_size
    int8_onnx_bytes = (int8_dir / "model.onnx").stat().st_size
    size_ratio = fp32_onnx_bytes / int8_onnx_bytes

    rss_before_fp32 = _measure_rss_mib()
    fp32_tok, fp32_sess = _build_session(fp32_dir, intra_threads)
    fp32_rss = _measure_rss_mib()
    fp32_vecs = _encode(fp32_tok, fp32_sess, corpus)
    fp32_latency = _benchmark_session(fp32_tok, fp32_sess, corpus, batch_sizes, warmup, iterations)
    del fp32_sess

    int8_tok, int8_sess = _build_session(int8_dir, intra_threads)
    int8_rss = _measure_rss_mib()
    int8_vecs = _encode(int8_tok, int8_sess, corpus)
    int8_latency = _benchmark_session(int8_tok, int8_sess, corpus, batch_sizes, warmup, iterations)
    del int8_sess

    parity = compute_embedding_parity(fp32_vecs, int8_vecs)
    single_key = str(batch_sizes[0])
    p95_speedup = (
        fp32_latency[single_key]["p95_ms"] / int8_latency[single_key]["p95_ms"]
        if int8_latency[single_key]["p95_ms"] > 0
        else 0.0
    )
    gate = evaluate_go_no_go(
        size_ratio=size_ratio,
        p95_speedup=p95_speedup,
        parity=parity,
        retrieval_delta=retrieval_delta,
    )

    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "intra_op_num_threads": intra_threads,
            "warmup": warmup,
            "iterations": iterations,
            "rss_before_load_mib": rss_before_fp32,
        },
        "models": {
            "fp32_version": fp32_manifest["model_version"],
            "int8_version": int8_manifest["model_version"],
        },
        "artifact_sizes": {
            "fp32_onnx_bytes": fp32_onnx_bytes,
            "int8_onnx_bytes": int8_onnx_bytes,
            "fp32_onnx_mib": round(fp32_onnx_bytes / (1024.0 * 1024.0), 2),
            "int8_onnx_mib": round(int8_onnx_bytes / (1024.0 * 1024.0), 2),
            "fp32_dir_mib": round(_dir_size_bytes(fp32_dir) / (1024.0 * 1024.0), 2),
            "int8_dir_mib": round(_dir_size_bytes(int8_dir) / (1024.0 * 1024.0), 2),
            "size_ratio": round(size_ratio, 3),
        },
        "memory_mib": {
            "fp32_rss_mib": fp32_rss,
            "int8_rss_mib": int8_rss,
        },
        "latency": {
            "fp32": fp32_latency,
            "int8": int8_latency,
        },
        "embedding_parity": parity,
        "retrieval_delta": retrieval_delta,
        "go_no_go": gate,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fp32-dir", type=Path, required=True)
    parser.add_argument("--int8-dir", type=Path, required=True)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    parser.add_argument("--corpus-file", type=Path)
    parser.add_argument("--batch-sizes", type=int, nargs="+", default=[1, 8, 32])
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--iterations", type=int, default=30)
    parser.add_argument("--intra-threads", type=int, default=4)
    parser.add_argument("--eval-fp32-json", type=Path)
    parser.add_argument("--eval-int8-json", type=Path)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    args = parser.parse_args(argv)

    retrieval_delta = None
    if args.eval_fp32_json and args.eval_int8_json:
        retrieval_delta = _compute_retrieval_delta(
            json.loads(args.eval_fp32_json.read_text(encoding="utf-8")),
            json.loads(args.eval_int8_json.read_text(encoding="utf-8")),
        )

    corpus = _load_corpus(args.golden, args.corpus_file)
    report = run_benchmark(
        args.fp32_dir,
        args.int8_dir,
        corpus=corpus,
        batch_sizes=args.batch_sizes,
        warmup=args.warmup,
        iterations=args.iterations,
        intra_threads=args.intra_threads,
        retrieval_delta=retrieval_delta,
    )
    rendered_json = json.dumps(report, indent=2) + "\n"
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(rendered_json, encoding="utf-8")
    if args.output_md is not None:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(format_markdown_report(report), encoding="utf-8")
    print(rendered_json)
    return 0 if report["go_no_go"]["eligible_for_default"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
