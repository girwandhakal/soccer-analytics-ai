# Benchmark Report — Load Testing & FP32 vs. Dynamic INT8 ONNX

- **Tracking Issue:** [#57](https://github.com/girwandhakal/soccer-analytics-ai/issues/57)
- **Date (UTC):** `2026-12-31`
- **Host:** `Windows-11-10.0.26300-SP0` (16 logical CPUs, Docker Desktop / WSL2 `Linux-5.15.167.4`)
- **Raw Summaries:** Checked into `evaluation/benchmarks/results/`

## Part 1 — Serving Load Tests (`k6` `0.57.0` via Docker)

Steady-state 15 s runs after a 3 s warmup (`1 VU`). Container CPU % and RAM/RSS polled via `docker stats --no-stream`.

| Target / Scenario | VUs | Requests | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error Rate | Container CPU Mean / Peak (%) | Container RAM Peak (MiB) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| `xpass-scorer` direct (`@champion`, `:3003`) | 10 | 4,015 | 267.18 | 33.45 | 63.28 | 108.43 | 0.00% | 90.48 / 107.68 | 232.10 |
| `xpass-scorer` direct (`@challenger`, `:3003`) | 10 | 3,961 | 263.63 | 33.69 | 59.37 | 132.64 | 0.00% | 90.68 / 109.17 | 242.40 |
| FastAPI `POST /api/v1/xpass/predict` (`:8000`) | 10 | 2,255 | 149.98 | 54.61 | 125.35 | 200.34 | 0.00% | 86.09 / 123.98 (`xpass`) | 252.90 (`xpass`) |
| `tactical-encoder` `batch=1` (`:3001`, dynamic batch) | 4 | 1,066 | 70.61 | 49.48 | 101.07 | 166.12 | 49.53% | 422.82 / 505.07 | 677.10 |
| `tactical-encoder` `batch=8` (`:3001`, `encode_batch`) | 2 | 190 | 12.49 | 140.25 | 251.93 | 274.93 | 1.05% | 353.31 / 445.60 | 684.60 |
| `tactical-encoder` `batch=32` (`:3001`, `encode_batch`) | 1 | 56 | 3.70 | 252.89 | 332.99 | 378.02 | 0.00% | 343.02 / 420.38 | 686.50 |
| Tactical search **cold** (Valkey miss, `:8000`) | 4 | 313 | 20.67 | 178.74 | 271.78 | 367.64 | 0.00% | 353.65 / 429.48 (`encoder`) | 677.10 (`encoder`) |
| Tactical search **warm** (Valkey hit, `:8000`) | 4 | 1,111 | 73.83 | 51.43 | 64.90 | 74.39 | 0.00% | 5.25 / 17.51 (`encoder`) | 677.30 (`encoder`) |

### Key Takeaways (Part 1)

- **Gateway overhead:** FastAPI `POST /api/v1/xpass/predict` (`XPassGateway` + `CircuitBreaker`) adds `+21.16 ms` p50 and `+62.08 ms` p95 at 10 concurrent VUs while keeping `0.00%` error rate and `p99 = 200.34 ms` (well below the `500 ms` `XPASS_TIMEOUT_MS` budget).
- **Valkey cache impact:** Warm cache hits deliver **3.57× higher RPS** (`20.67 → 73.83`), **3.48× lower p50** (`178.74 → 51.43 ms`), **4.19× lower p95** (`271.78 → 64.90 ms`), **4.94× lower p99** (`367.64 → 74.39 ms`), and cut `tactical-encoder` CPU from `353.65%` down to `5.25%` (**67× reduction**).
- **Encoder dynamic-batching saturation:** Under 4 concurrent single-query VUs on CPU, `tactical-encoder` hits `422.82%` mean / `505.07%` peak CPU and `49.53%` errors because `EncoderModel.encode` enforces a `max_latency_ms=40` online batching deadline. Pre-batched ingestion (`batch=32`, `encode_batch`) sustains **118.4 texts/s** with `0.00%` errors.

## Part 2 — FP32 vs. Dynamic INT8 ONNX (`BAAI/bge-small-en-v1.5`)

Benchmarked inside `onnxruntime==1.22.1` (`CPUExecutionProvider`, `intra_op_num_threads=4`, `warmup=5`, `iterations=25`) on `golden_queries.json` text queries (`34` samples). See `evaluation/benchmarks/results/quant-bge-small.json`.

### Artifact Size & Memory

| Metric | FP32 (`bge-small-en-v1.5-onnx-v1`) | INT8 (`bge-small-en-v1.5-onnx-int8-v1`) | Ratio |
| --- | ---: | ---: | ---: |
| `model.onnx` size (MiB) | 126.91 | 32.24 | **3.94× smaller** |
| Artifact directory total (MiB) | 127.82 | 33.15 | 3.86× smaller |
| RSS after session load (MiB) | 658.18 | 677.23 | — |

### Inference Latency & Throughput

| Batch | FP32 p50 (ms) | INT8 p50 (ms) | FP32 p95 (ms) | INT8 p95 (ms) | FP32 p99 (ms) | INT8 p99 (ms) | p95 Speedup | FP32 texts/s | INT8 texts/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 16.27 | 5.03 | 21.42 | 7.39 | 40.46 | 8.45 | **2.90×** | 57.7 | **182.0** |
| 8 | 94.81 | 36.25 | 130.93 | 46.11 | 137.12 | 49.20 | **2.84×** | 82.3 | **217.3** |
| 32 | 376.30 | 127.93 | 487.23 | 187.02 | 578.03 | 205.00 | **2.61×** | 83.1 | **240.0** |

### Embedding Parity & Go/No-Go Verdict

| Check | Value | Threshold | Result |
| --- | ---: | --- | --- |
| `size_ratio` | `3.936×` | `>= 2.5×` | **PASS** |
| `p95_speedup` (`batch=1`) | `2.899×` | `>= 1.3×` | **PASS** |
| `cosine_mean` (`34` queries) | `0.9779` | `>= 0.990` | **FAIL** |
| `cosine_p5` (`34` queries) | `0.9726` | `>= 0.975` | **FAIL** |
| `cosine_min` / `max_abs_diff` | `0.9706` / `0.0482` | informational | — |

**Verdict: Keep FP32 (`bge-small-en-v1.5-onnx-v1`) as default.** Naive dynamic INT8 quantization achieves a **3.94× size reduction** and **2.90× p95 latency speedup** (directly addressing the `batch=1` CPU bottleneck observed in Part 1), but misses the cosine-parity gate (`0.9779 < 0.990` mean, `0.9726 < 0.975` p5). Follow-up work should evaluate ONNX graph preprocessing (`quant_pre_process`), selective MatMul-only quantization, or retrieval-delta evaluation on the full 42-case `golden_queries.json` before promoting INT8.
