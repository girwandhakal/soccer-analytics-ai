# <img src="frontend/src/app/icon.svg" alt="" width="28" height="28" align="absmiddle" /> Soccer Analytics AI

A full-stack soccer analytics & MLOps platform for the 2022 FIFA World Cup built on [StatsBomb Open Data](https://github.com/hudl/open-data). It combines an agentic natural-language-to-SQL analyst, hybrid vector tactical search, an interactive **xPass** pass-completion simulator backed by **MLflow** and **Champion–Challenger ONNX serving**, player/team comparisons, and custom exportable dashboards.

<p>
  <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#benchmarks--results">Benchmarks</a> ·
  <a href="#engineering-overview">Engineering</a> ·
  <a href="#first-time-setup">First-time setup</a> ·
  <a href="#run-locally">Run locally</a>
</p>

---

## Features

- **Analyst Chat (Text-to-SQL):** Ask statistical or tactical questions in plain English. Multi-turn conversations carry entities and filters across follow-ups, validate generated SQL before execution, recover from query errors, and stream intermediate reasoning steps over SSE.
- **Interactive xPass Simulator (`/simulator`):** Draw hypothetical passes directly on the pitch, toggle height (`Ground` / `Low` / `High`), delivery type, and pressure, and compare **`V1 | V2 | Both`** (`@challenger` vs `@champion`) live with counterfactual feature contributions and model metadata.
- **Tactical Possession Search & Replay:** Search World Cup possessions by natural-language description or find structurally similar plays. Results replay on an interactive pitch with event markers and optional StatsBomb 360° freeze frames.
- **Comparison Workbench:** Compare players and teams side by side with stage and positional cohort filters, per-90 differences, percentile benchmarks, paired shot maps, and radar/pizza charts.
- **Visualizations:** Structured, validated chart specs rendered with ECharts and D3/SVG—including shot maps, pass networks, pass sonars, pitch heatmaps, xG timelines, quadrant scatters, pizza/radar charts, KPI cards, and tables.
- **Custom Dashboards & PDF Export:** Pin visuals from Chat or Compare onto a draggable, resizable grid persisted in PostgreSQL, organize multiple dashboards, and export layouts to multi-page PDFs client-side.
- **Saved History & Prompt Suggestions:** Reload prior conversations with their charts and reasoning steps, and explore supported queries through context-aware prompt suggestions.

---

## Architecture

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart LR
    UI["Next.js Web App<br/>Chat · Compare · /simulator"] -->|REST / SSE| API["FastAPI Backend"]
    API --> Agent["LangGraph Analyst"]
    API --> Search["Hybrid Tactical Search"]
    API --> XPassGW["xPass Gateway<br/>Circuit Breaker"]
    Agent --> SQL["SQLGlot Gate<br/>Read-only SQL"]
    Agent --> LLM["OpenAI API"]
    Agent --> Search
    Search --> GW["Inference Gateway<br/>Cache & Circuit Breaker"]
    GW --> Cache[("Valkey")]
    GW --> Encoder["tactical-encoder (:3001)<br/>BentoML · ONNX bge-small"]
    XPassGW --> Scorer["xpass-scorer (:3003)<br/>BentoML · ONNX LightGBM<br/>@champion & @challenger"]
    MLflow["MLflow (:5000)<br/>Tracking & Model Registry"] -->|promote + parity check| Scorer
    SQL --> DB[("PostgreSQL + pgvector")]
    Search --> DB
    ETL["Batch Ingestion Pipeline"] --> DB
    API -.->|metrics| Prom["Prometheus & Grafana<br/>Dashboards & Alerts"]
    Encoder -.->|metrics| Prom
    Scorer -.->|metrics| Prom
```

---

## Benchmarks & Results

Offline **xPass** model metrics recorded from the exported LightGBM ONNX artifact manifests (`services/xpass_scorer/artifacts/{champion,challenger}/manifest.json`) using 5-fold `match_id`-grouped cross-validation:

| Alias | Model Version | Training Set | Eval Split | Log Loss | Brier | ROC-AUC | PR-AUC | ECE (10-bin) | ONNX Max \|Δ\| |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `@champion` (`V2`) | `soccer-xpass-v4` | WC 2022 (64 matches, 61,895 passes, refit) | 5-fold CV | `0.2442` | `0.0741` | `0.9239` | `0.9819` | `0.0054` | `1.79e-7` |
| `@challenger` (`V1`) | `soccer-xpass-v2` | External open-data (266 matches, 244,212 passes) | 5-fold CV | `0.2511` | `0.0770` | `0.9242` | `0.9811` | `0.0038` | `1.19e-7` |
| `@challenger` (`V1`) | `soccer-xpass-v2` | External open-data (266 matches, 244,212 passes) | WC 2022 hold-out (zero-shot) | `0.2390` | `0.0725` | `0.9273` | `0.9828` | `0.0055` | `1.19e-7` |

> **Online latency, load testing & quantization benchmarks:** See [evaluation/benchmarks/BENCHMARK_REPORT.md](evaluation/benchmarks/BENCHMARK_REPORT.md) (raw JSON/Markdown summaries in `evaluation/benchmarks/results/`).

| Benchmark (`k6` / `onnxruntime`, CPU) | Throughput | p50 (ms) | p95 (ms) | p99 (ms) | Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| `xpass-scorer` direct (`@champion`, 10 VUs) | `267.18 RPS` | `33.45` | `63.28` | `108.43` | `0.00%` errors, `232.1 MiB` peak RAM |
| FastAPI `POST /api/v1/xpass/predict` (10 VUs) | `149.98 RPS` | `54.61` | `125.35` | `200.34` | `0.00%` errors, `< 500 ms` timeout budget |
| Tactical search **cold** vs **warm** Valkey (4 VUs) | `20.67 → 73.83 RPS` | `178.74 → 51.43` | `271.78 → 64.90` | `367.64 → 74.39` | **4.19×** p95 speedup, **67×** lower encoder CPU |
| `bge-small-en-v1.5` FP32 → dynamic INT8 (`batch=1`) | `57.7 → 182.0 texts/s` | `16.27 → 5.03` | `21.42 → 7.39` | `40.46 → 8.45` | **3.94×** smaller (`126.9 → 32.2 MiB`), **2.90×** p95 faster; cosine `0.9779` (kept FP32 default) |

---

## Engineering Overview

### Data Engineering

<p align="center">
  <img src="assets/readme/data-pipeline.svg" alt="Medallion data pipeline flowchart: StatsBomb JSON to raw, core, analytics, and pgvector schemas" width="100%" />
</p>

- **Medallion Architecture:** Raw StatsBomb JSON payloads are preserved in `raw`, normalized into relational tables in `core`, aggregated into approved reporting tables and views in `analytics`, and indexed for retrieval in `ai`.
- **Idempotent Batch Ingestion:** Migrations and loaders run inside transactional, repeatable stages using PostgreSQL bulk `COPY` for large event tables.
- **Shared Metric Catalog:** A versioned JSON catalog defines formulas, exclusions, role buckets, and per-90 rules once so chat queries, comparisons, and dashboards stay consistent.
- **Event-Derived Data Fixes:** Player on-pitch intervals are reconstructed from match events rather than unreliable raw lineup spans, and off-pitch 360° broadcast coordinates are preserved without clipping.

<p align="center">
  <img src="assets/readme/pitch-diagram.svg" alt="Minimalist black-and-white pitch schematic showing attacking direction normalization and 360 freeze-frame markers" width="100%" />
</p>

### ML, MLOps & Retrieval Engineering

- **xPass Pipeline & MLflow Registry:** Shared 20-feature open-play pass contract (`ml/xpass_features.py`), external `hudl/open-data` extractor with hard World Cup 2022 hold-out guards (`ml/build_xpass_dataset.py`), dual-mode LightGBM trainer with 5-fold `match_id`-grouped CV (`ml/train_xpass.py`), and containerized **MLflow** Tracking Server & Model Registry (`services/mlflow/`, Compose `mlops` profile backed by PostgreSQL).
- **Champion–Challenger ONNX Serving:** `xpass-scorer` (`services/xpass_scorer/`, port `3003`) serves both `@champion` and `@challenger` from a single lightweight BentoML + ONNX Runtime container using alias-scoped artifact mounts (`artifacts/{champion,challenger}/`) with SHA-256 manifest verification. Promotion (`ml/promote_xpass.py`) verifies ONNX parity before flipping aliases—no image rebuild required. Local feature contributions use counterfactual perturbations inside ONNX Runtime without shipping `shap` in the serving image.
- **Dual-Index Hybrid Search:** Possessions are indexed in `pgvector` using both dense text embeddings (`bge-small-en-v1.5` served via ONNX in `tactical-encoder`, port `3001`) and standardized spatial feature vectors, combined with **Reciprocal Rank Fusion (RRF)** and HNSW indexing.
- **Resilience & Graceful Degradation:** Inference gateways isolate `tactical_encoder` and `xpass_scorer` with separate **circuit-breaker** Prometheus labels and timeouts. Search adds **Valkey** caching with automatic fallback to PostgreSQL full-text search (`tsvector` + GIN); the xPass proxy (`GET /api/v1/xpass/models`, `POST /api/v1/xpass/predict`) returns `404` for unknown aliases without tripping the breaker.
- **Metric Re-ranking:** Explicit requests for fastest, longest, highest-xG, or pass-count plays reorder candidate matches using underlying event statistics.

### Agentic AI & SQL Safety

```mermaid
%%{init: {'theme': 'neutral'}}%%
flowchart TD
    Start(["User Turn"]) --> Load["Load Session & Context"]
    Load --> Plan["Resolve Entities & Route Intent"]
    Plan --> Search["Tactical Search"]
    Plan --> Spatial["Pitch Visual Tools"]
    Plan --> Compare["Comparison Tool"]
    Plan --> Gen["Generate SQL"]
    Gen --> Gate["AST Validation & Read-Only Execution"]
    Gate -->|retry on error| Gen
    Gate --> Synth["Synthesize Answer & Charts"]
    Search --> Synth
    Spatial --> Synth
    Compare --> Synth
    Synth --> Save["Persist Turn & Stream SSE"]
```

- **LangGraph Orchestration:** Stateful workflow with entity resolution, intent routing, bounded SQL repair, and structured error handling.
- **Defense-in-Depth SQL Gate:** Generated queries pass **SQLGlot** AST parsing (single read-only `SELECT`/`UNION`, approved `analytics` relations only, blocked write/unsafe nodes) and execute inside a read-only PostgreSQL transaction under a restricted database role.
- **Idempotent Streaming API:** FastAPI streams reasoning progress and final validated responses over SSE, with PostgreSQL-backed turn locking for safe retries and per-turn token/cost tracking.

### Observability, Evaluation & CI

- **Grafana Dashboards:** Auto-provisioned dashboards track both **Tactical Search** (`aiops_tactical_search.json`) and **xPass Model Serving** (`aiops_xpass_serving.json`)—comparing `champion` vs `challenger` RPS, `p50`/`p95`/`p99` ONNX inference latency, predicted probability mean/median/spread/heatmaps, FastAPI gateway status & latency, circuit-breaker state (`xpass_scorer` vs `tactical_encoder`), and scrape health.
- **Prometheus Alerting:** `infrastructure/prometheus/alerting.yml` defines 7 rules across `xpass_serving` and `inference_resilience` (`XPassInferenceLatencyHigh`, `XPassGatewayLatencyHigh`, `XPassGatewayErrorRateHigh`, `XPassMeanProbShift`, `InferenceCircuitBreakerOpen`, `InferenceCircuitBreakerHalfOpenStuck`, `ServiceScrapeDown`) with idle-stack denominator guards and client `alias_not_found` `404` exclusion.
- **Drift Detection & Promotion Gate:** `ml/drift_check.py` computes pure-NumPy feature drift (smoothed PSI for all `12` continuous and `8` binary features, two-sample KS with `D >= 0.05` effect-size gating and `min_samples = 500`) and outcome/calibration metrics (`log_loss`, `brier_score`, 10-bin `ece_10bin`), writing JSON and self-contained HTML reports with inline SVG reliability curves. `ml/promotion_gate.py` runs a paired `@champion`-vs-candidate check on a shared `match_id`-grouped hold-out slice (enforcing a `0.0005` `log_loss` improvement margin plus `brier_score <= 0.001` and `ece_10bin <= 0.005` guardrails, with optional match-level block bootstrap 95% CIs and `--dry-run` by default) and delegates to `ml.promote_xpass.promote()` only when `--apply` is passed.
- **Evaluation Gates:** Automated retrieval evaluation (`evaluation/tactical_search/`) benchmarks golden query sets for Recall, MRR, filter compliance, and cold/warm latency; the Text-to-SQL evaluation suite (`evaluation/text_to_sql/`) gates execution accuracy, 100% AST safety rejection, clarification accuracy, retry rate, and cost/turn; and `evaluation/benchmarks/` houses reproducible `k6` load tests and FP32 vs. dynamic INT8 ONNX quantization benchmarks.
- **CI/CD:** Path-filtered GitHub Actions workflows run backend unit tests, PostgreSQL/`pgvector` migration and role-isolation checks, frontend lint/type-check/build, `encoder-docker-smoke`, `xpass-docker-smoke` (repo-root build, synthetic `champion`/`challenger` ONNX fixtures with distinct probabilities, `/healthz`, `/readyz`, `/v1/predict`, `404`, and `/metrics` checks), `observability-validate` (`promtool` + Grafana JSON validation), two-tier eval gates for tactical retrieval (`eval-gate.yml`) and the Text-to-SQL analyst (`text-to-sql-eval-gate.yml`: `20` deterministic PR cases + `60` live LLM cases), and the weekly `xpass-drift-gate.yml` workflow targeting `[self-hosted, soccer-world-cup]`.

---

## Tech Stack

| Layer | Technologies |
| --- | --- |
| **Frontend** | Next.js, React, TypeScript, Tailwind CSS, `assistant-ui`, ECharts, D3, `react-grid-layout`, `pdfmake`, Zustand |
| **Backend & Agents** | Python, FastAPI, Pydantic, LangGraph, OpenAI API, SQLGlot, `psycopg` |
| **Data & Vector Store** | PostgreSQL with `pgvector` (HNSW, `tsvector`/GIN), StatsBomb Open Data |
| **ML, MLOps & Serving** | LightGBM, MLflow (Tracking & Registry), BentoML (`xpass-scorer`, `tactical-encoder`), ONNX Runtime, `BAAI/bge-small-en-v1.5`, NumPy, `scikit-learn`, Valkey |
| **Observability & CI** | Prometheus (scraping + alerting rules), `promtool`, Grafana, Docker Compose, GitHub Actions, `pytest` |

---

## Run locally

For a new checkout, complete [first-time setup](#first-time-setup) below. Then open two terminals in the repository root.

**Terminal 1 · API**

```powershell
.\.venv\Scripts\Activate.ps1
python -m uvicorn backend.api.main:app --reload --port 8000
```

If you installed the backend in Conda, activate that environment in place of `.venv`.

**Terminal 2 · Web app**

```powershell
cd frontend
npm run dev
```

Open [the app](http://localhost:3000) or jump straight to the [xPass Simulator](http://localhost:3000/simulator). Check service health at [API health](http://127.0.0.1:8000/api/v1/health). With Compose profiles running, MLflow is at [`:5000`](http://127.0.0.1:5000), Prometheus at [`:9090`](http://127.0.0.1:9090), and Grafana at [`:3002`](http://127.0.0.1:3002).

---

## First-time setup

Install Python 3.13, Node.js 24 with npm, Git, and PostgreSQL (or Docker Desktop for the containerized `pgvector`, Valkey, encoder, and monitoring services). Run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt "uvicorn[standard]"
npm --prefix frontend ci
```

### Option A · Docker Compose (includes `pgvector` and Valkey)

```powershell
Copy-Item .env.example .env
docker compose up -d
```

Add your `OPENAI_API_KEY` to `.env`. To also start the BentoML services (`tactical-encoder` and `xpass-scorer`), MLflow, and Prometheus/Grafana stack:

```powershell
docker compose --profile serving --profile mlops --profile observability up -d
```

### Option B · Local PostgreSQL

Start PostgreSQL (with `pgvector` installed for migration `008`) and create a database. If you already have a database for this project, use its connection URL and skip `createdb`.

```powershell
createdb -h 127.0.0.1 -U postgres world_cup_2022
```

Create or update `.env` in the repository root using your own credentials. Use a PostgreSQL account that can run the migrations, including creating the `analyst_readonly` role.

```dotenv
DATABASE_URL=postgresql://postgres:YOUR_PASSWORD@127.0.0.1:5432/world_cup_2022
OPENAI_API_KEY=YOUR_OPENAI_API_KEY
```

The OpenAI key is required for Chat. Set `OPENAI_MODEL` if you need to use a different model available to your account.

### Load the World Cup data

Run this once for an empty database. If `data/raw/world-cup-2022/manifest.json` already exists, skip the clone and extract commands.

```powershell
git clone --depth 1 https://github.com/hudl/open-data.git open-data-master
python -m data.ingestion.extract --source open-data-master/data
python -m data.ingestion.migrate
python -m data.ingestion.load_raw
python -m data.ingestion.load_core
python -m data.ingestion.build_analytics
```

### Train & promote xPass models (optional)

With MLflow running (`--profile mlops`), train, log, and promote `soccer-xpass` models with ONNX parity verification:

```powershell
python -m ml.build_xpass_dataset          # optional external hudl/open-data (WC 2022 excluded)
python -m ml.train_xpass --dataset wc2022
python -m ml.promote_xpass --version <N> --alias champion
```

### Build tactical sequence embeddings (optional)

With the `tactical-encoder` service running (or pass `--offline-onnx` after exporting local ONNX artifacts):

```powershell
python -m data.ingestion.build_sequences
```

Start both servers using the commands under [Run locally](#run-locally).

---

## Testing & Evaluation

```powershell
# Unit tests (no database or encoder required)
python -m pytest -m "not integration and not encoder and not eval"

# Integration tests against PostgreSQL
python -m pytest -m integration

# Live encoder contract tests
python -m pytest -m encoder

# Tactical retrieval evaluation
python -m evaluation.tactical_search.run_eval --golden evaluation/tactical_search/golden_queries.json

# Text-to-SQL analyst evaluation (deterministic PR-safe mode, no OpenAI tokens)
python -m evaluation.text_to_sql.run_eval --mode deterministic --golden evaluation/text_to_sql/pr_golden_cases.json

# Text-to-SQL analyst evaluation (live LLM mode; requires OPENAI_API_KEY and populated DB)
python -m evaluation.text_to_sql.run_eval --mode live --golden evaluation/text_to_sql/golden_cases.json --output-json eval-text-to-sql-live.json

# xPass drift check & paired champion-vs-challenger promotion gate (dry-run by default)
python -m ml.drift_check --help
python -m ml.promotion_gate --help
```

Reproducible `k6` serving load tests and FP32 vs. dynamic INT8 ONNX quantization scripts live under [evaluation/benchmarks/](evaluation/benchmarks/README.md), with checked-in summaries in [BENCHMARK_REPORT.md](evaluation/benchmarks/BENCHMARK_REPORT.md).

### Analyst Tracing & Metrics (Opt-in, Fail-open)

`backend/agents/tracing.py` instruments every LangGraph analyst turn (turn root, entity resolution/routing, LLM calls with token/USD cost from `backend/agents/cost.py`, SQLGlot validation/execution/repair attempts, typed tool calls, and chart validation) and exposes low-cardinality Prometheus metrics (`analyst_turns_total`, `analyst_turn_duration_seconds`, `analyst_sql_validations_total`, `analyst_sql_repairs_total`, `analyst_llm_cost_usd_total`, `analyst_tool_invocations_total`) on `/metrics`.

Tracing is disabled by default and **fail-open**: if a collector is unreachable or unconfigured, chat turns still succeed. Enable it with environment variables:

```dotenv
ANALYST_TRACING_ENABLED=true
ANALYST_TRACING_BACKEND=langfuse   # or: otel
TRACE_LOG_CONTENT=false            # default: hashes user text & omits raw rows; secrets are always redacted
```

With the `observability` Compose profile running (`docker compose --profile observability up -d`), inspect low-cardinality analyst metrics in Prometheus (`:9090`) and Grafana (`:3002`), or open your configured Langfuse / OTel collector UI for per-turn span trees.

---

## Repository Structure

```text
.
├── .github/workflows/           # CI, retrieval & Text-to-SQL eval gates, xPass drift/promotion gate
├── assets/readme/               # Monochrome SVG diagrams for README
├── backend/                     # FastAPI, LangGraph agent, tracing, SQL gate, tools, gateways
├── data/                        # Ingestion pipeline, migrations, metric catalog, scaler artifact
├── evaluation/
│   ├── benchmarks/              # k6 load tests, FP32 vs. INT8 ONNX benchmark, checked-in results
│   ├── tactical_search/         # Golden queries, synthetic PR fixtures, eval runner
│   └── text_to_sql/             # 60-case live & 20-case deterministic PR eval suites
├── frontend/                    # Next.js app (Chat, Compare, Dashboard, Simulator, visualizations)
├── infrastructure/              # Prometheus config/alerting and Grafana dashboards
├── ml/                          # xPass features, dataset builder, trainer, promoter, drift & gate
├── services/                    # BentoML ONNX microservices & MLflow server
│   ├── mlflow/                  # Tracking server & Model Registry container
│   ├── tactical_encoder/        # bge-small-en-v1.5 embedding service (:3001)
│   └── xpass_scorer/            # Champion/Challenger xPass service (:3003)
├── tests/                       # Unit, integration, encoder, and eval tests
├── docker-compose.yml           # Local data, serving, and observability services
├── ARCHITECTURE.md              # Architecture and service contracts
└── CHANGELOG.md                 # Release notes
```

---

## Attribution

Match, event, lineup, and 360° data are sourced from [StatsBomb Open Data](https://github.com/hudl/open-data) (2022 FIFA World Cup). Follow StatsBomb's attribution guidelines when publishing or sharing derived outputs.
