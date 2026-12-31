# Changelog

## 2026-12-30 23:50-06:00 — Load testing and FP32 vs. dynamic INT8 ONNX benchmark (Closes #57)

### What changed
- **Load-test harness (`evaluation/benchmarks/load/`):** Added `k6` scenarios for `xpass-scorer` (`@champion` vs `@challenger`), `tactical-encoder` (dynamic batching `batch=1` vs `encode_batch` `8`/`32`), FastAPI `POST /api/v1/xpass/predict` gateway overhead, and tactical search cold vs warm Valkey cache runs, orchestrated by `run_load_bench.py` with Docker fallback (`grafana/k6:0.57.0`), `docker stats` CPU/RAM polling, and JSON + Markdown summaries.
- **Additive INT8 ONNX quantization (`services/tactical_encoder/export_onnx.py`, `service.py`):** Added `INT8_MODEL_VERSION = "bge-small-en-v1.5-onnx-int8-v1"`, `SUPPORTED_MODEL_VERSIONS`, `verify_manifest()`, `quantize_model()`, and opt-in allowlist loading via `TACTICAL_EMBED_MODEL_VERSION` while keeping FP32 `bge-small-en-v1.5-onnx-v1` as default.
- **Quantization benchmark & tests (`evaluation/benchmarks/quantize_bench.py`, `tests/test_quantize_bench.py`):** Benchmarked FP32 vs dynamic INT8 across artifact size, RSS, latency (`p50`/`p95`/`p99`), throughput, L2-normalized embedding parity, and automated go/no-go thresholds.
- **Verified results & docs (`evaluation/benchmarks/BENCHMARK_REPORT.md`, `evaluation/benchmarks/results/`, `README.md`):** Checked in reproducible Part 1 and Part 2 benchmark summaries and linked them from `README.md`.

### Why
- Provides reproducible latency, throughput, memory, cache-speedup, and quantization-parity baselines before promoting INT8 or tuning dynamic batching deadlines.

### Key design choices
- Kept `bge-small-en-v1.5-onnx-v1` (FP32) as default after naive dynamic INT8 failed the cosine-parity gate (`0.9779 < 0.990` mean, `0.9726 < 0.975` p5) despite `3.94x` smaller size and `2.90x` p95 speedup.
- Stored benchmark reports and compact summaries under `evaluation/benchmarks/` (leaving `docs/` unused and raw traces/ONNX artifacts gitignored).
- Preserved existing serving contracts, `ci.yml`, `eval-gate.yml`, and database schemas.

## 2026-12-30 23:47-06:00 — Text-to-SQL analyst eval gate and opt-in tracing (Closes #58)

### What changed
- **Opt-in, fail-open tracing & metrics (ackend/agents/tracing.py):** Added a lightweight tracing layer supporting no-op default, optional langfuse and otel adapters, an in-memory unit-test sink, automatic secret/DSN/token redaction, TRACE_LOG_CONTENT privacy gating, SQL error taxonomy classification, and low-cardinality Prometheus metrics (nalyst_turns_total, nalyst_turn_duration_seconds, nalyst_sql_validations_total, nalyst_sql_repairs_total, nalyst_llm_cost_usd_total, nalyst_tool_invocations_total).
- **Graph instrumentation (ackend/agents/graph.py):** Wrapped compiled turns in _TracedGraph (nalyst_turn root span + turn metrics) and instrumented plan_and_resolve, _invoke_tracked/_stream_tracked (reusing ackend/agents/cost.py), generate_sql, execute_sql, typed tools (un_spatial_tools, un_comparison, un_tactical_search), and alidate_charts.
- **Golden benchmark, runner & CI (evaluation/text_to_sql/, .github/workflows/text-to-sql-eval-gate.yml):** Added a 60-case versioned benchmark (golden_cases.json), 20-case deterministic PR-safe subset (pr_golden_cases.json), CLI runner (un_eval.py) mirroring evaluation/tactical_search/run_eval.py, and a two-tier CI workflow (eval-pr-deterministic on ubuntu-latest + eval-live-llm on [self-hosted, soccer-world-cup]).
- **Tests & docs (	ests/, README.md):** Added 	ests/test_text_to_sql_eval.py and 	ests/test_agent_tracing.py, and documented eval execution and tracing configuration in README.md.

### Why
- Brings the LangGraph Text-to-SQL analyst to the same automated regression, SQL safety, cost accounting, and observability rigor as the existing 	actical_search evaluation gate.

### Key design choices
- Reused ackend/agents/cost.py (estimate_cost_usd, TokenCostTracker) and existing prometheus-client rather than duplicating pricing logic or forcing new dependency pins / heavy Compose services.
- Kept tracing strictly opt-in and fail-open so collector outages, missing SDKs, or serialization errors never fail analyst turns.
- Preserved existing analyst SSE contracts, nalyst_readonly permissions, database schemas, ci.yml, and eval-gate.yml.
## 2026-12-30 23:39-06:00 â€” xPass drift detection and automated promotion gate (Closes #56)

### What changed
- **Drift detection (`ml/drift_check.py`):** Added a pure-NumPy feature and calibration drift CLI outputting JSON and self-contained HTML reports (inline SVG reliability curve, zero external assets). Computes quantile-binned smoothed PSI for all `12` continuous features, two-bin smoothed PSI for all `8` binary features, pure-NumPy two-sample KS `(D, p)` with effect-size gating, and outcome/calibration metrics (`log_loss`, `brier_score`, 10-bin `ece_10bin`, reliability bins, optional baseline deltas).
- **Promotion gate (`ml/promotion_gate.py`):** Added a paired champion-vs-challenger gate evaluated on a shared match-grouped hold-out slice enforcing `log_loss` improvement margin (`0.0005`), `brier_score` (`<= 0.001`) and `ece_10bin` (`<= 0.005`) non-regression guardrails, optional match-level block bootstrap 95% CIs, and `--dry-run` default safety. Delegates actual promotion to `ml.promote_xpass.promote()` only when `--apply` is passed and the gate passes.
- **Workflow & tests (`.github/workflows/xpass-drift-gate.yml`, `tests/`):** Added a weekly scheduled / `workflow_dispatch` workflow targeting `[self-hosted, soccer-world-cup]` that captures drift exit code `1` so `status` is exported before uploading artifacts, plus offline unit tests in `tests/test_xpass_drift.py` and `tests/test_xpass_promotion_gate.py`.

### Why
- Closes the full `xPass` MLOps loop (`train â†’ track â†’ serve â†’ monitor â†’ detect drift â†’ retrain â†’ gate`) by catching input covariate shifts and calibration degradation that Prometheus `XPassMeanProbShift` alone cannot detect.

### Key design choices
- Implemented exact empirical-CDF two-sample KS with Stephens-adjusted asymptotic Kolmogorov p-value in pure NumPy so drift checks and unit tests require zero new dependency pins beyond `requirements-dev.txt`.
- Paired KS p-value with a minimum effect size (`D >= 0.05`) and required `min_samples = 500` to prevent large-N and small-sample false alarms.
- Always evaluated `@champion` and candidate models on the exact same held-out slice grouped by `match_id` and delegated promotion to `ml.promote_xpass.promote()` so ONNX export parity is verified before reassigning aliases.

## 2026-12-23 00:45-06:00 â€” xPass observability: Grafana dashboard, Prometheus alerts, and CI Docker smoke test (Closes #54)

### What changed
- **Grafana & Prometheus (`infrastructure/`):** Added auto-provisioned `xPass Model Serving` dashboard (`infrastructure/grafana/dashboards/aiops_xpass_serving.json`) comparing `champion` vs `challenger` request rate, `p50`/`p95`/`p99` ONNX latency, predicted probability mean/median/spread/heatmaps, FastAPI gateway status/latency, circuit-breaker state (`xpass_scorer` vs `tactical_encoder`), and scrape health. Added `infrastructure/prometheus/alerting.yml` wired via relative `rule_files` in `prometheus.yml` and bind-mounted in `docker-compose.yml`.
- **Metric hygiene (`backend/`, `services/xpass_scorer/`):** Pre-registered `inference_circuit_breaker_state{service="xpass_scorer"}` to `0` at import time in `backend/services/inference_gateway.py` and added explicit sub-second buckets `(0.001..2.5)` to `xpass_inference_seconds` in `services/xpass_scorer/service.py`.
- **CI (`.github/workflows/ci.yml`):** Expanded the `backend` path filter with `ml/**` and `services/xpass_scorer/**`; added `xpass-docker-smoke` (repo-root build, synthetic `champion`/`challenger` ONNX fixtures with distinct probabilities, `/healthz`, `/readyz`, `/v1/predict`, unknown-alias `404`, and `/metrics` assertions) and `observability-validate` (`promtool` + Grafana JSON validation); registered both in `ci-gate.needs`.

### Why
- Closes the observability and CI gap on top of the live online `xPass` metrics already emitted by `xpass-scorer` and FastAPI (offline CV/hold-out quality metrics remain in MLflow).

### Key design choices
- Excluded client `status="alias_not_found"` `404`s from error-rate alerting and added minimum-traffic denominator guards so idle stacks do not false-alert.
- Generated deterministic synthetic ONNX artifacts centered on a real pitch pass inside CI because `/services/xpass_scorer/artifacts/` is gitignored; asserted distinct probabilities between `champion` and `challenger` to catch broken alias routing.
- Used a relative `rule_files: ["alerting.yml"]` path so `promtool check config` works identically on host/CI and inside the Prometheus container.

## 2026-12-20 18:30-06:00 â€” Interactive xPass simulator, MLflow pipeline, and Championâ€“Challenger serving (Closes #47, Closes #48)

### What changed
- **ML pipeline & MLflow (`ml/`, `services/mlflow/`):** Added shared 20-feature open-play `xPass` contract (`ml/xpass_features.py`), external `hudl/open-data` extractor (`ml/build_xpass_dataset.py` with hard WC 2022 hold-out guards), dual-mode trainer (`ml/train_xpass.py` supporting `--dataset external` and `--dataset wc2022` with 5-fold `match_id`-grouped CV metrics/plots + all-64-match refit), alias-scoped promotion (`ml/promote_xpass.py` exporting & verifying ONNX parity before flipping aliases), and a containerized MLflow Tracking Server & Model Registry (`services/mlflow/`, Compose `mlops` profile backed by Postgres `mlflow` DB + `mlflow_data` volume).
- **Multi-model BentoML serving & FastAPI gateway (`services/xpass_scorer/`, `backend/`):** Added a lightweight ONNX Runtime BentoML container on port `3003` (`profile: [serving]`, repo-root `.dockerignore`, mounted `artifacts/{champion,challenger}/`), SHA-256 manifest verification, per-alias Prometheus metrics (`model_alias` label scraped by Prometheus), `GET /api/v1/xpass/models`, `POST /api/v1/xpass/predict` with unknown-alias `404` handling (without tripping the circuit breaker), parameterized `CircuitBreaker` labels (`tactical_encoder` vs `xpass_scorer`), and live `model_family` / `feature_count` / `cv_metrics` metadata passthrough.
- **Interactive Pass Simulator UI (`frontend/`):** Added the `/simulator` route and `Simulator` nav pill with direct pitch drawing (`pass-pitch.tsx`, floating zero-shift tap-target hint pill + pulsing start ring), distinct pass controls (`Ground / Low / High` sliding toggle, expanding delivery dropdown, pressure switch), **`V1 | V2 | Both`** Championâ€“Challenger switcher (`V1` = external `soccer-xpass-v2`, `V2` = WC 2022 `soccer-xpass-v4`), animated zero-shift readouts (`Important features` with aligned `V1 | V2` comparison and no subtitle, `Model info` with separate parenthetical-free metric rows), and exact concentric border radii (`r_outer - border - padding`) across 5 frontend components.
- **Tests:** Added `tests/test_xpass_features.py` and `tests/test_xpass_service.py` covering leakage guards, feature derivation, counterfactual zero-length skipping, manifest verification, alias routing, `404` non-tripping behavior, circuit-breaker gauge isolation, and FastAPI proxy validation.

### Why
- Closes the repository's biggest MLOps gap by adding a real end-to-end trained tabular model with experiment tracking, Model Registry alias promotion/rollback, ONNX parity verification, per-alias observability, and a live hypothetical-pass simulator tailored to World Cup 2022.

### Key design choices
- Kept WC 2022 `core.*` / `analytics.*` / `ai.*` tables untouched and trained/archived external data separately in gitignored `data/raw/xpass-train/` so the app database remains strictly World Cup 2022.
- Served both `@champion` (WC 2022, 64 matches / 61,895 passes) and `@challenger` (external, 266 matches / 244,212 passes) from one lightweight BentoML container using alias-scoped artifact directories (`no image rebuild` needed on alias swaps) and MLflow-logged provenance.
- Used `build_counterfactual_batch()` for model-faithful local feature contributions inside ONNX Runtime without adding `shap` to the serving image.

## 2026-12-19 00:57-06:00 â€” CI workflows and two-tier tactical retrieval eval gate (Closes #44)

- Added `.github/workflows/ci.yml` with path-filtered jobs and a single `ci-gate` status aggregator covering backend unit tests (`pytest -m "not integration and not encoder and not eval"`), PostgreSQL + `pgvector/pgvector:pg18` migration idempotency and `analyst_readonly` isolation checks, `frontend/` lint/type-check/build, and `services/tactical_encoder` Docker build + live HTTP smoke checks (`/healthz`, `/readyz`, `/metrics`, and `test_live_encoder_contract`).
- Added pinned backend/test dependencies in `requirements-dev.txt`, strict pytest markers in `pyproject.toml`, and class/method-level `integration` and `encoder` markers across 10 test files so 65 pure unit tests run on every PR without external databases or raw StatsBomb data.
- Added `.github/workflows/eval-gate.yml` with a two-tier evaluation gate: a synthetic 10-possession PR fixture (`pr_golden_fixtures.json`, `pr_golden_queries.json`, `load_pr_fixtures.py`) reusing `http_embedder` and `validate_vectors` against live `pgvector` + `tactical-encoder`, and a full 42-case World Cup gate targeting `[self-hosted, soccer-world-cup]` runners. Extended `run_eval.py` with `--output-json`, `--summary-md`, and threshold flags, backed by `tests/test_eval_runner.py`.

## 2026-12-18 01:54-06:00 â€” Tactical possession search and replay (Closes #38)

- Added tactical search and **Find Similar Plays** to help analysts find World Cup possessions by playing pattern, match context, or similarity to a selected play. Results can be pinned to dashboards and exported to PDF.
- Indexed StatsBomb possessions with pgvector and added a BentoML encoder, Valkey caching, and PostgreSQL keyword fallback. Explicit fastest, longest, highest-xG, and pass-count requests can use event statistics for ordering.
- Added a pitch replay with a single play/pause control, event markers, a selected-event readout, and optional StatsBomb 360Â° freeze frames. Added retrieval benchmarks and service metrics to track search quality and latency.

## 2026-12-17 13:40-06:00 â€” Workspace visual polish, rasterized home hero, and seamless view transitions

- Replaced the `.chat-pitch-strip` rectangle on the Chat home view with a full-bleed mezzotint-stippled soccer ball background ([home-soccer-ball.jpg](frontend/public/images/home-soccer-ball.jpg)) in [thread.aui.tsx](frontend/src/components/thread.aui.tsx) and removed the outer top padding in [analyst-chat.tsx](frontend/src/components/chat/analyst-chat.tsx) so the top navigation floats transparently over the canvas.
- Unified all workspace views (`Chat`, `Compare`, and `Dashboard`) with a shared `.page-top-gradient` in [globals.css](frontend/src/app/globals.css), removed the top horizontal divider bars in [compare-view.tsx](frontend/src/components/compare/compare-view.tsx) and [dashboard-view.tsx](frontend/src/components/dashboard/dashboard-view.tsx), and made collapsed left sidebars float at `top-0 left-0` without a vertical strip.
- Added subtle depth shadows to white chart and KPI cards in [chart-card.tsx](frontend/src/components/charts/chart-card.tsx) and [delta-kpi-grid.tsx](frontend/src/components/compare/delta-kpi-grid.tsx).
- Fixed the Compare initial empty-state flash (`entitiesLoading`) in [compare-view.tsx](frontend/src/components/compare/compare-view.tsx) and kept `CompareView` mounted after first visit with `.page-top-gradient` on [workspace-shell.tsx](frontend/src/components/workspace-shell.tsx) to eliminate white flashes during view transitions.

## 2026-12-17 00:19-06:00 â€” Match and player comparison mode (Closes #29)

- Added a comparison workbench for players and teams, with stage and cohort controls, per-90 differences, and charts that can be pinned to dashboards.
- Added weighted comparison rates and dynamic percentile benchmarks. Paired shot maps share an xG scale, and radar and pizza charts show the cohort benchmark.
- Routed head-to-head questions in Analyst Chat to comparison visuals and refined the workspace typography, controls, and metric cards for easier scanning.

## 2026-12-16 20:24-06:00 â€” Dashboard & chart UX polish, vertical shot map, and hold-to-delete

### What changed
- **Vertical Shot Map**: Oriented `attacking_half` pitches vertically in [soccer-pitch.tsx](frontend/src/components/charts/soccer-pitch.tsx) (goal at top, `-3 -3 86 65` landscape viewBox) so shot maps fill wide cards cleanly.
- **Chart & KPI consistency**: Removed the bottom hover pill in [pitch-charts.tsx](frontend/src/components/charts/pitch-charts.tsx), tightened `pie_chart` outer radius/label width in [echarts-options.ts](frontend/src/components/charts/echarts-options.ts) to prevent side clipping, and unified [kpi-card.tsx](frontend/src/components/charts/kpi-card.tsx) + [dashboard-pdf.tsx](frontend/src/components/dashboard/dashboard-pdf.tsx) + [graph.py](backend/agents/graph.py) to use the editable subtitle instead of an uneditable context pill.
- **Multi-page delineators & seamless skeleton handoffs**: Replaced `getPdfPageBreakY` with `getPdfPageBreaks` in [dashboard-pdf-layout.ts](frontend/src/components/dashboard/dashboard-pdf-layout.ts) (stopping page packing on first overflow so page breaks stay clean across columns), and added a persistent single-layer `280ms` skeleton crossfade handoff in [dashboard-view.tsx](frontend/src/components/dashboard/dashboard-view.tsx) and [chart-card.tsx](frontend/src/components/charts/chart-card.tsx).
- **Hold-to-confirm deletion**: Added [hold-to-delete-button.tsx](frontend/src/components/hold-to-delete-button.tsx) (`1500ms` hold with circular progress ring) for deleting dashboards and saved chats in [dashboard-view.tsx](frontend/src/components/dashboard/dashboard-view.tsx) and [analyst-chat.tsx](frontend/src/components/chat/analyst-chat.tsx).

## 2026-12-10 16:25-06:00 â€” Suggest prompts in analyst chat (Closes #26)

- Added prompt suggestions to new and follow-up chats so users can discover supported World Cup analyses. The feed alternates between charts and one-time queries every five seconds, drawing from 24 starters and the latest completed turn.
- The existing input types each suggestion over half a second and shows it immediately with reduced motion. Tab copies the full suggestion into an editable draft, and users submit it separately.

## 2026-12-10 12:14-06:00 â€” Add saved analyst chat history (Closes #24)

- Added a collapsible Chat sidebar for starting, reopening, and deleting conversations so earlier World Cup analysis is available after a reload.
- The existing PostgreSQL conversation records supply titles from the first completed prompt and restore assistant responses, reasoning, and charts when a chat is reopened.

## 2026-12-10 10:46 -06:00 â€” Export custom dashboards as downloadable PDFs (Closes #21)

### What changed
- Added an icon-only **Export PDF** button ([dashboard-export-button.tsx](frontend/src/components/dashboard/dashboard-export-button.tsx)) in the [dashboard-view.tsx](frontend/src/components/dashboard/dashboard-view.tsx) title row with lazy-loaded PDF generation, spinner/status announcements, empty-state disabling, and retry on failure.
- Implemented client-side 12-column grid-faithful PDF assembly via `pdfmake` ([dashboard-pdf.tsx](frontend/src/components/dashboard/dashboard-pdf.tsx), [dashboard-pdf-layout.ts](frontend/src/components/dashboard/dashboard-pdf-layout.ts)) with styled cards, repeating `page / total` header on multi-page exports, aspect-matched ECharts/pitch PNGs, selectable KPI/legend text, and `Part k of M` continuation pages for dense horizontal bar charts (`> 14` rows).
- Added a subtle foreground `Page 1` break indicator on the dashboard canvas aligned with the PDF pagination boundary, plus radial chart label wrapping and `firstInitialLast` player name formatting on horizontal bar y-axes in [echarts-options.ts](frontend/src/components/charts/echarts-options.ts).

### Why
- Let users save and share curated dashboards offline in a print-ready layout without rerunning analyst queries or adding backend PDF infrastructure.

## 2026-12-09 23:56 -06:00 â€” KPI cards, persistent workspace shell, and dashboard/pitch UX polish

### What changed
- Added deterministic `kpi_card` support across the analyst pipeline and frontend ([backend/agents/graph.py](backend/agents/graph.py), [backend/api/schemas.py](backend/api/schemas.py), [backend/api/visuals.py](backend/api/visuals.py), [kpi-card.tsx](frontend/src/components/charts/kpi-card.tsx)) with inline-editable subtitles persisted via `PATCH /api/v1/dashboards/{id}/widgets/{widget_id}`.
- Unified Chat and Dashboard under a persistent [workspace-shell.tsx](frontend/src/components/workspace-shell.tsx) so toggling views preserves state, avoids chart re-animation flashes, and keeps the top bar and gradient background consistent.
- Added widget deletion (`DELETE /api/v1/dashboards/{id}/widgets/{widget_id}`), bounded grid dragging (`bounded: true`), single-click widget selection, skeleton loading states, and invisible scrollbars in [dashboard-view.tsx](frontend/src/components/dashboard/dashboard-view.tsx) and [globals.css](frontend/src/app/globals.css).
- Fixed pitch chart hover tooltip clipping/layout shift and constrained fullscreen pitch modals with smooth `100ms` exit animations in [pitch-charts.tsx](frontend/src/components/charts/pitch-charts.tsx) and [chart-card.tsx](frontend/src/components/charts/chart-card.tsx).

## 2026-12-09 13:44 -06:00 â€” Custom dashboards and chat-only navigation (Closes #18)

- Users can pin charts from Chat to a current, previous, or new dashboard and return to rename dashboards or rearrange and resize widgets.
- Chat and Dashboard replace the standalone player, team, and match explorers, making Chat the entry point for soccer analysis.
- PostgreSQL stores chart definitions, dataset snapshots, and widget coordinates so dashboards reload without rerunning analyst queries. Apply migration 007 before starting the updated API.

## 2026-12-09 10:08 (-06:00) â€” Frontend Modernization, Spatial Pitch Visuals & Chart UX (#16, Closes #15)

### What changed
- Added spatial pitch tools ([backend/tools/spatial.py](backend/tools/spatial.py)) and extended [backend/api/schemas.py](backend/api/schemas.py), [backend/api/visuals.py](backend/api/visuals.py), [backend/agents/state.py](backend/agents/state.py), and [backend/agents/graph.py](backend/agents/graph.py) to support LLM-planned visual responses (`bar_chart`, `quadrant_scatter`, `pizza_chart`, `radar_chart`, `xg_timeline`, `heatmap_matrix`, `shot_map`, `pass_network`, `pitch_heatmap`, `pass_sonar`) with clean figure-name titles and no chart footnotes.
- Modernized the frontend design system ([layout.tsx](frontend/src/app/layout.tsx), [globals.css](frontend/src/app/globals.css), [site-nav.tsx](frontend/src/components/site-nav.tsx), [thread.aui.tsx](frontend/src/components/thread.aui.tsx)) with `Plus Jakarta Sans` + `JetBrains Mono`, a cool-slate and tactical-emerald palette, frosted sticky navigation, surface-elevation composer focus, and reduced-motion-safe microanimations.
- Updated [chart-card.tsx](frontend/src/components/charts/chart-card.tsx), [chart-renderer.tsx](frontend/src/components/charts/chart-renderer.tsx), [echarts-options.ts](frontend/src/components/charts/echarts-options.ts), [soccer-pitch.tsx](frontend/src/components/charts/soccer-pitch.tsx), and [pitch-charts.tsx](frontend/src/components/charts/pitch-charts.tsx) with `ChartSkeleton` loading outlines, staggered draw-in animations, dynamic scrollable height for large horizontal bar charts, `confine: true` tooltips, and long-format + adaptive-radius `pizza_chart` support.
- Removed the redundant "Goals vs xG" chart from [teams/page.tsx](frontend/src/app/teams/page.tsx) and polished explorer/detail pages ([players/[id]/page.tsx](frontend/src/app/players/[id]/page.tsx), [teams/[id]/page.tsx](frontend/src/app/teams/[id]/page.tsx), [matches/page.tsx](frontend/src/app/matches/page.tsx), [matches/[id]/page.tsx](frontend/src/app/matches/[id]/page.tsx)).

### Why
- Deliver the advanced spatial and statistical visualization engine (#15) alongside a cohesive, modern sports-analytics UI with responsive charts and smooth visual feedback.

### Key design & implementation choices
- **Dynamic scrollable bar charts & confined tooltips:** Computed horizontal bar chart heights from row count with `interval: 0` category labels and `overflow-x-hidden` + `confine: true` so large rankings (32+ teams/players) render every label without squishing or flashing horizontal scrollbars.
- **Outline-first chart loading & staggered draw-in:** Rendered `ChartSkeleton` during visual/spatial generation stages and added reduced-motion-safe draw-in animations across both ECharts and D3/SVG pitch layers.

## 2026-12-08 23:12 (-06:00) â€” Interactive pie charts and chat progress (#14)

- Added interactive pie charts for part-to-whole questions, with percentage labels and a table view. For goals by match period, the analyst counts own goals once and treats extra time and shootouts separately.
- Streamed task names into each reply's Thinking panel and animated the individual stages. Reserved space for message actions so earlier replies stay copyable without shifting the chat.
- Used validated SQL result rows for the chart and suppressed duplicate Mermaid source in chart replies.

## 2026-12-08 20:40 (-06:00) â€” Phase 3: Website & Visual Responses (`FastAPI` REST/SSE + `Next.js` / `assistant-ui`) (#11)

### What changed
- Added [006_add_turn_api_contracts.sql](data/migrations/006_add_turn_api_contracts.sql) extending `ai.conversation_turns` with `client_turn_id`, `turn_state` (`in_flight`, `completed`, `error`), `reasoning_steps`, `datasets`, `charts`, `'partial'` status support, and unique indexes for idempotent retries and single in-flight turn enforcement.
- Added FastAPI backend under `backend/api/` ([schemas.py](backend/api/schemas.py), [visuals.py](backend/api/visuals.py), [explorers.py](backend/api/explorers.py), [main.py](backend/api/main.py)) exposing `/api/v1/health`, `/api/v1/editions`, `/api/v1/players`, `/api/v1/teams`, `/api/v1/matches` (plus `/events`), and conversation lifecycle + SSE streaming (`POST /api/v1/conversations/{id}/turns`).
- Extended [state.py](backend/agents/state.py) and [graph.py](backend/agents/graph.py) to track `reasoning_steps`, synthesize validated `datasets`/`charts` via `build_visual_payload`, and support atomic `in_flight` â†’ `completed` turn updates.
- Scaffolded Next.js App Router frontend under `frontend/` with `assistant-ui` (`Thread`, `Reasoning`, `ToolGroup`, `MarkdownText`, custom SSE `ChatModelAdapter`), ECharts visual components + table toggles ([chart-renderer.tsx](frontend/src/components/charts/chart-renderer.tsx), [data-table.tsx](frontend/src/components/charts/data-table.tsx)), `Lora` typography, and `#fffcf2` / `#29339b` / `#252422` theming across Chat, Player Explorer, Team Explorer, and Match Explorer.
- Added [test_visual_contracts.py](tests/test_visual_contracts.py), [test_api_explorers.py](tests/test_api_explorers.py), and [test_api_chat_sse.py](tests/test_api_chat_sse.py).

### Why
- Deliver the Phase 3 web interface and visual response contract (`ARCHITECTURE.md` Â§9, Â§13â€“14) so users can explore 2022 World Cup players, teams, and matches or query the LangGraph analyst via streaming SSE with validated inline charts.

### Key design & implementation choices
- **Same-origin Next.js proxy:** Routed `/api/v1/:path*` through `next.config.ts` rewrites to FastAPI so browser REST and SSE `fetch` requests avoid cross-origin friction.
- **Minimal `assistant-ui` integration:** Kept only `Thread`, collapsible `Reasoning`, `ToolFallback`, and `MarkdownText` wired to a custom `AsyncGenerator` SSE client, while rendering `visual_response` tool calls inline outside the collapsed tool-call group so charts appear immediately.
- **Closed chart contract & DB-backed idempotency:** Enforced dataset/column validation in `backend/api/visuals.py` before persistence and used PostgreSQL row locks + partial unique indexes to guard `client_turn_id` retries and concurrent turns.

## 2026-12-08 19:52 (-06:00) â€” Phase 2: Conversational SQL Analyst (`LangGraph` + `gpt-6-luna` + `SQLGlot`) (#9)

### What changed
- Added [004_create_ai_analyst_schema.sql](data/migrations/004_create_ai_analyst_schema.sql) and [005_add_turn_token_costs.sql](data/migrations/005_add_turn_token_costs.sql) creating `ai.conversations`, `ai.conversation_turns` (with token usage and estimated USD cost columns), and the read-only `analyst_readonly` PostgreSQL role scoped to `analytics.*`.
- Added SQL safety and schema context modules under `backend/sql/` ([validator.py](backend/sql/validator.py), [executor.py](backend/sql/executor.py), [schema_context.py](backend/sql/schema_context.py)) and extended [db.py](data/ingestion/db.py) with `resolve_env` and `resolve_analyst_dsn`.
- Added accent-insensitive player/team entity resolution ([resolve_entity.py](backend/tools/resolve_entity.py)) and the LangGraph analyst workflow ([state.py](backend/agents/state.py), [cost.py](backend/agents/cost.py), [graph.py](backend/agents/graph.py), [cli.py](backend/agents/cli.py)) supporting multi-turn entity/filter carryover, clarification, bounded SQL repair, and `--trace` node/cost output.
- Added [test_sql_gate.py](tests/test_sql_gate.py) and [test_analyst_graph.py](tests/test_analyst_graph.py).

### Why
- Deliver a reliable, safe natural-language-to-SQL analyst over the Gold `analytics.*` layer with multi-turn memory, strict read-only database isolation, and cost/token observability ahead of the Phase 3 web API and UI.

### Key design & implementation choices
- **LLM selection (`gpt-6-luna`):** Replaced `gpt-5-mini` (scheduled for Dec 11, 2026 shutdown) with `gpt-6-luna` (active, `1.05M` context, \$0.10/1M input, \$0.50/1M output, eligible for OpenAI data-sharing complimentary daily tokens).
- **Defense-in-depth SQL gate:** Combined SQLGlot PostgreSQL AST validation (single `SELECT`/`UNION`, `analytics.*` allowlist, `LIMIT <= 100`) with `SET TRANSACTION READ ONLY` + `SET LOCAL ROLE analyst_readonly` + `5000ms` timeout (Option A fallback to `DATABASE_URL`).
- **Centralized token & cost tracking:** Tracked `input_tokens`, `cached_tokens`, `output_tokens`, `reasoning_tokens`, and `estimated_cost_usd` directly inside LangGraph node invocations so both `--trace` CLI runs and `ai.conversation_turns` persistence share one source of truth.

## 2026-12-08 17:18 (-06:00) â€” Phase 1 (Gold): Analytics Schema, Metric Catalog & Core-to-Analytics Build (#7)

### What changed
- Added [catalog.json](data/metrics/catalog.json) (`v1.0.0`) defining exact formulas, exclusions, null handling, and `GK`/`DF`/`MF`/`FW` role-bucket mappings.
- Added [003_create_analytics_schema.sql](data/migrations/003_create_analytics_schema.sql) creating the `analytics` PostgreSQL schema, 4 summary tables (`player_match_stats`, `team_match_stats`, `player_stats`, `team_stats`), 3 curated views (`v_shots`, `v_passes`, `v_match_timeline`), and indexes.
- Added [build_analytics.py](data/ingestion/build_analytics.py) to compute and atomically load `analytics.*` from `core.*` with reconciliation checks.
- Added [test_analytics_build.py](tests/test_analytics_build.py) with unit tests for metric helpers and live PostgreSQL parity checks against `core.*` and `#2` baselines.

### Why
- Complete the Phase 1 Gold (`analytics`) layer in PostgreSQL so UI explorers and the Phase 2 Text-to-SQL AI Analyst share one versioned, reconciled set of metrics and approved relations.

### Key design & implementation choices
- **Pass completion denominator:** Excluded `Unknown` (`394`) and `Injury Clearance` (`42`) passes from `pass_attempts` (`68,079` attempts, `56,346` completed) so fair-play stoppages and unrecorded outcomes do not penalize completion percentage.
- **Progressive passes & chance creation:** Defined progressive passes geometrically (`25%` closer to `(120, 40)` or `>= 10` yards forward in the opponent's half, excluding set-piece restarts) and computed `xa` by joining `assisted_shot_id` to `core.shots.statsbomb_xg`.
- **Unfiltered positional percentiles:** Computed `PERCENT_RANK()` per `(competition_id, season_id, role_bucket)` across all players with `minutes_played > 0` without a minimum-minutes cutoff.
- **SQL-native build:** Executed aggregations and window functions directly in PostgreSQL, reusing `analytics.v_shots` and `analytics.v_passes` to avoid duplicating metric logic.

## 2026-12-08 13:50 (-06:00) â€” Phase 1 (Silver): Core PostgreSQL Schema & Raw-to-Core Normalization (#5)

### What changed
- Added [002_create_core_schema.sql](data/migrations/002_create_core_schema.sql) defining the `core` PostgreSQL schema and 11 relational tables (`competition_editions`, `teams`, `players`, `matches`, `match_teams`, `lineups`, `player_intervals`, `events`, `shots`, `passes`, `event_360`) with foreign keys, check constraints, and indexes.
- Added [load_core.py](data/ingestion/load_core.py) to normalize `raw` StatsBomb 2022 World Cup JSON payloads into `core` with pre-commit parity validation and atomic PostgreSQL loading.
- Added [test_core_ingestion.py](tests/test_core_ingestion.py) covering unit normalization/validation rules and live PostgreSQL parity assertions against the 2022 World Cup EDA baselines (`64` matches, `32` teams, `128` match-teams, `234,637` events, `1,494` shots, `68,515` passes, `203,882` 360 frames, `172` match goals, `228` cards).
- Updated [AGENTS.md](AGENTS.md) with the `## Changelog` policy for major merges into `main`.

### Why
- Establish a clean, typed, relational Silver layer (`core`) in PostgreSQL before building Gold (`analytics`) metrics and the conversational SQL analyst, resolving the raw StatsBomb JSON quirks uncovered during EDA (#2).

### Key design & implementation choices
- **Sparse event subtypes:** Stored non-shot/non-pass event payloads (`carry`, `duel`, `goalkeeper`, `dribble`, `clearance`, `block`, etc.) in `core.events.payload` (`jsonb`) to keep `core` compact without losing fields.
- **Player appearance intervals:** Derived `core.player_intervals` from match events (`Starting XI`, `Substitution`, `Player On/Off`, red/second-yellow cards, and `Half End` period lengths including stoppage time) instead of trusting raw `lineup[].positions[]` (which contained 20 reversed intervals).
- **360 coordinate bounds:** Omitted `[0, 120] Ã— [0, 80]` check constraints on `core.event_360` because `31,638` valid off-pitch broadcast points exist, while enforcing pitch bounds on `core.events`, `core.shots`, and `core.passes`.
- **Idempotent atomic reload:** Used a single transaction with `TRUNCATE ... CASCADE` + `executemany` (small tables) + PostgreSQL `COPY` (large tables) so reloads are fast, leave no stale rows, and roll back cleanly on error.
