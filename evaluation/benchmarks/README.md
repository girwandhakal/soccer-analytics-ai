# Load Testing & ONNX Quantization Benchmarks

Reproducible harness for benchmarking:

1. **Part 1 — Serving Load Tests (`k6`):**
   - `xpass-scorer` (`POST http://127.0.0.1:3003/v1/predict`, comparing `@champion` vs `@challenger`)
   - `tactical-encoder` (`POST http://127.0.0.1:3001/v1/embed`, single-query dynamic batching vs pre-batched `8` / `32`)
   - FastAPI `POST http://127.0.0.1:8000/api/v1/xpass/predict` (gateway + circuit-breaker overhead)
   - FastAPI `POST http://127.0.0.1:8000/api/v1/sequences/search` (cold vs warm Valkey cache)
2. **Part 2 — FP32 vs. Dynamic INT8 ONNX Quantization (`BAAI/bge-small-en-v1.5`):**
   - Artifact size, peak RSS, single-query/batched latency (`p50`/`p95`/`p99`), throughput, embedding parity (cosine similarity & max abs diff), and retrieval quality delta (`Recall@5`, `MRR@10`, filter compliance).

## Quick Start

### Part 1 — Load Tests

The runner uses a local `k6` binary when installed and falls back to `docker run grafana/k6:0.57.0` automatically.

```bash
# xPass scorer direct (@champion and @challenger)
python -m evaluation.benchmarks.load.run_load_bench \
  --target xpass --label xpass-direct-champion \
  --target-url http://127.0.0.1:3003/v1/predict \
  --model-alias champion --vus 10 --duration 30s

python -m evaluation.benchmarks.load.run_load_bench \
  --target xpass --label xpass-direct-challenger \
  --target-url http://127.0.0.1:3003/v1/predict \
  --model-alias challenger --vus 10 --duration 30s

# FastAPI gateway overhead
python -m evaluation.benchmarks.load.run_load_bench \
  --target xpass --label xpass-gateway-champion \
  --target-url http://127.0.0.1:8000/api/v1/xpass/predict \
  --model-alias champion --vus 10 --duration 30s

# Tactical encoder (single-query dynamic batching and pre-batched 8/32)
python -m evaluation.benchmarks.load.run_load_bench \
  --target encoder --label encoder-batch1 \
  --target-url http://127.0.0.1:3001/v1/embed \
  --batch-size 1 --vus 4 --duration 30s

python -m evaluation.benchmarks.load.run_load_bench \
  --target encoder --label encoder-batch32 \
  --target-url http://127.0.0.1:3001/v1/embed \
  --batch-size 32 --vus 2 --duration 30s

# Tactical search cold vs warm Valkey cache
python -m evaluation.benchmarks.load.run_load_bench \
  --target search --label search-cold \
  --target-url http://127.0.0.1:8000/api/v1/sequences/search \
  --cache-mode cold --vus 4 --duration 20s

python -m evaluation.benchmarks.load.run_load_bench \
  --target search --label search-warm \
  --target-url http://127.0.0.1:8000/api/v1/sequences/search \
  --cache-mode warm --vus 4 --duration 20s
```

### Part 2 — FP32 vs. INT8 ONNX Export & Benchmark

```bash
# Export FP32 baseline (unchanged default)
python services/tactical_encoder/export_onnx.py --output /tmp/bge-fp32

# Quantize to dynamic INT8 with distinct model_version & SHA-256 manifest
python services/tactical_encoder/export_onnx.py \
  --quantize int8 --fp32-dir /tmp/bge-fp32 --output /tmp/bge-int8

# Benchmark size, RSS, latency, throughput, parity, and optional retrieval eval JSONs
python -m evaluation.benchmarks.quantize_bench \
  --fp32-dir /tmp/bge-fp32 \
  --int8-dir /tmp/bge-int8 \
  --output-json evaluation/benchmarks/results/quant-bge-small.json \
  --output-md evaluation/benchmarks/results/quant-bge-small.md
```

## Go/No-Go Thresholds (INT8 → Default)

| Check | Threshold |
|---|---|
| `model.onnx` size ratio | `>= 2.5x` smaller |
| `p95` latency speedup | `>= 1.3x` faster |
| Cosine similarity mean | `>= 0.990` |
| Cosine similarity p5 | `>= 0.975` |
| `Recall@5` drop | `<= 0.02` |
| `MRR@10` drop | `<= 0.02` |
| Filter compliance | `== 1.00` |

## Artifacts

Compact JSON and Markdown summaries are checked into `evaluation/benchmarks/results/` and synthesized in `evaluation/benchmarks/BENCHMARK_REPORT.md`. Raw CSV/NDJSON traces and local ONNX exports stay gitignored.
