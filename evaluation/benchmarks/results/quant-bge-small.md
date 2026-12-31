# FP32 vs. Dynamic INT8 ONNX Benchmark (`BAAI/bge-small-en-v1.5`)

- **Timestamp (UTC):** `2026-12-31T05:48:39.139113+00:00`
- **Go/No-Go Verdict:** **FAIL (keep FP32 default)**
- **Host:** `Linux-5.15.167.4-microsoft-standard-WSL2-x86_64-with-glibc2.41` (16 CPUs, `intra_op_num_threads=4`)

## Artifact Size & Memory

| Metric | FP32 | INT8 | Ratio / Delta |
|---|---:|---:|---:|
| `model.onnx` (MiB) | 126.91 | 32.24 | 3.94x smaller |
| Directory total (MiB) | 127.82 | 33.15 | — |
| Peak RSS after load (MiB) | 658.18 | 677.23 | — |

## Inference Latency & Throughput

| Batch | FP32 p50 (ms) | INT8 p50 (ms) | FP32 p95 (ms) | INT8 p95 (ms) | FP32 p99 (ms) | INT8 p99 (ms) | p95 Speedup | FP32 texts/s | INT8 texts/s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 16.267 | 5.031 | 21.419 | 7.389 | 40.459 | 8.449 | 2.90x | 57.7 | 182.0 |
| 8 | 94.810 | 36.250 | 130.934 | 46.109 | 137.124 | 49.196 | 2.84x | 82.3 | 217.3 |
| 32 | 376.295 | 127.933 | 487.229 | 187.023 | 578.029 | 204.995 | 2.61x | 83.1 | 240.0 |

## Embedding Parity (L2-normalized)

| Metric | Value |
|---|---:|
| Samples | 34 |
| Cosine mean | 0.977859 |
| Cosine p5 | 0.972585 |
| Cosine min | 0.970559 |
| Max abs diff | 0.048212 |
| Mean abs diff | 0.008513 |

## Go/No-Go Checks

| Check | Value | Threshold | Passed |
|---|---:|---|---|
| `size_ratio` | 3.936 | `>= 2.5` | PASS |
| `p95_speedup` | 2.899 | `>= 1.3` | PASS |
| `cosine_mean` | 0.977859 | `>= 0.99` | FAIL |
| `cosine_p5` | 0.972585 | `>= 0.975` | FAIL |
