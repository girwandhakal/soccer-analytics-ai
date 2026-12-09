# 2022 FIFA World Cup AI Analytics Platform

**Status** · Proposed architecture. The workspace currently contains a StatsBomb Open Data snapshot. The application, service contracts, and repository layout below describe the target implementation.

### Implementation guide

The first milestone is a reproducible import of the 2022 tournament. The first AI milestone is a reliable natural-language-to-SQL analyst. Follow the [implementation sequence](#14-implementation-sequence) for prerequisites and completion checks. Each milestone can be verified before the next layer is introduced.

| Task | Read first |
| --- | --- |
| Import data or add a metric | [Batch ingestion](#3-source-data-and-batch-ingestion) and [PostgreSQL model](#4-postgresql-model) |
| Implement or change analyst behavior | [Conversational request flow](#5-conversational-request-flow), [Text-to-SQL](#6-natural-language-to-sql), [RAG](#7-schema-rag-and-knowledge-rag), and [tool contracts](#8-deterministic-tool-contracts) |
| Build an explorer or chat feature | [API and visual response contracts](#9-api-and-visual-response-contracts) |
| Start services or measure a change | [Model serving](#10-model-inference-and-serving), [local operation](#11-local-operation-and-observability), and [evaluation](#12-evaluation) |

The proposed relation names, endpoint paths, and response fields are starting contracts for implementation. Choose the exact model tag during the conversational SQL milestone. Set the minutes threshold, progression and chance-creation definitions, and query budgets before writing the fixtures that depend on them. Use the versioned metric catalog and published dataset as the references for analytical behavior across SQL, tools, explorers, and evaluation.

## 1. Scope and user experience

The platform is a local-first soccer analytics website for the 64 matches and 32 national teams of the 2022 FIFA World Cup. It combines natural-language analysis with interactive explorers backed by the same data and metric definitions. The tournament is a completed historical dataset and ingestion is an explicit batch operation. The data, database, and application stack run locally on one computer, using the OpenAI API (`gpt-5-mini`, eligible for complimentary daily tokens under data sharing) for LLM inference.

| Area | Capabilities |
| --- | --- |
| AI Analyst | Ask questions in natural language, compare players or teams, request visualizations, and refine previous questions. Answers can combine computed statistics and cited tactical context. |
| Player Explorer | Browse totals, per-90 rates, match splits, rankings, positional percentiles, head-to-head comparisons, and playing-style neighbors. |
| Team Explorer | Inspect tournament and match performance, xG and goals, opponent splits, passing patterns, and tactical evidence where available. |
| Match Explorer | Browse match metadata, lineups, event timelines, shot maps, passing networks, and performance over time. |

Start with one tournament edition. Keep competition and season identity in data keys, API filters, and retrieval metadata so future editions, leagues, and seasons can follow the same ingestion and query paths.

## 2. System topology

```mermaid
flowchart LR
    Browser[Next.js browser UI] -->|REST and SSE| API[FastAPI]
    API -->|Typed explorer queries| Analytics[Analytics and visualization tools]
    API -->|Chat turns| Graph[LangGraph]
    Graph --> SQL[Text-to-SQL]
    Graph --> RAG[Schema and knowledge retrieval]
    Graph --> Analytics
    Graph --> Gateway[Inference gateway]
    RAG --> Gateway
    Analytics --> Gateway
    Gateway --> OpenAI[OpenAI API · gpt-5-mini]
    Gateway --> Text[BentoML text models]
    Gateway --> ML[FastAPI xG service]
    Gateway --> Cache[(Valkey)]
    API --> DB[(PostgreSQL and pgvector)]
    SQL --> DB
    RAG --> DB
    Analytics --> DB
    Files[StatsBomb JSON and curated documents] --> ETL[Python, Pandas and dbt Core]
    ETL --> DB
```

| Component | Responsibility |
| --- | --- |
| Next.js, TypeScript, Tailwind | Chat and explorer routes, filters, conversation state in the UI, and typed rendering. ECharts renders statistical charts. D3 handles custom pitch and network geometry. |
| FastAPI | Request validation, session ownership, REST explorer queries, chat stream lifecycle, and response contract validation. |
| LangGraph | Entity resolution, intent routing, bounded tool execution and SQL correction, evidence assessment, and final response synthesis. |
| PostgreSQL and pgvector | Durable data, transformation outputs, retrieval indexes, player vectors, and conversation history. |
| Valkey | Reusable inference or retrieval results keyed by inputs and versions, with a time to live. A cache miss or outage falls back to the owning service. |
| Python, Pandas, dbt Core | Python and Pandas handle extraction and normalization. dbt Core is the target for SQL transforms and data quality checks and can be introduced after a first Python/Pandas import. |
| Docker Compose | Local process wiring, persistent volumes, service dependencies, and optional observability and model-serving profiles. |

Explorer requests use typed service queries directly. Chat uses the same metric definitions and analytical functions through the graph. The browser talks to FastAPI through a same-origin route and receives structured data through REST or server-sent events (SSE).

## 3. Source data and batch ingestion

The primary source is StatsBomb Open Data. The local snapshot under `open-data-master/open-data-master/` identifies the tournament as competition `43`, season `106`. Its `data/matches/43/106.json` contains 64 matches and 32 distinct team IDs. Every listed match ID has a file under `data/events/`, `data/lineups/`, and `data/three-sixty/` in this snapshot. Check 360 availability again for each import and track availability at the event level. A match file establishes file coverage while individual records determine which events have frames.

Use this snapshot as the first import input. The original design also identifies `statsbombpy` as an optional retrieval path. Any retrieval path should feed the same bronze-to-gold pipeline and record its source revision.

| Layer | Inputs and outputs |
| --- | --- |
| Bronze | Discover match IDs from `matches/43/106.json` and ingest only their event, lineup, and available 360 files. Preserve the unmodified JSON files and load replayable JSON payloads into `raw`. Record the source revision, file paths, and batch ID. |
| Silver | Normalize nested records with Python and Pandas. Preserve provider identifiers, match stage, event index, period, timestamps, participants, and source coordinates. Derive player appearance intervals from lineup and event data. Attach 360 frames to event IDs when available. |
| Gold | Derive player and team match facts, tournament totals, percentile cohorts, and approved spatial views from normalized data. Use the same published relation and metric contracts for an initial Python/Pandas build and the target dbt Core models. Record the dataset revision and metric catalog version used to build each published release. |
| Knowledge corpus | Ingest permitted match reports, tactical analyses, profiles, and terminology with source URL, title, publisher, document revision, and applicable entity and tournament tags. Keep source attribution with each chunk. |

Run the pipeline against a selected source revision. Stage changes, validate the result, then publish a complete release. A rerun of the same inputs produces the same logical rows and avoids duplicate IDs. If a build fails, the previous published release stays available. Validate expected match and team counts, two opposing teams per match, required file coverage, primary-key uniqueness, referential integrity, coordinate bounds, and aggregate reconciliation. Reconcile modeled goals and scorelines with explicit treatment of own goals and shootouts. Report optional-field coverage separately from required inputs.

Display StatsBomb attribution on relevant outputs and apply the supplied terms and logo requirements when publishing or sharing analysis. Review the local license and the terms for each third-party document before incorporation or redistribution. [StatsBomb snapshot README](open-data-master/open-data-master/README.md)

## 4. PostgreSQL model

| Schema | Relations and grain |
| --- | --- |
| `raw` | `matches` retains one source match record per match ID and ingestion revision. `events`, `lineups`, and `three_sixty` each retain the corresponding source file payload per match ID and ingestion revision. |
| `core` | `competition_editions` has one row per source competition and season. `players`, `teams`, and `matches` retain provider identity. `match_teams` has two rows per match. `lineups` identifies roster entries by match, team, and player. `player_intervals` stores periods of on-pitch participation. `events` has one row per source event UUID. `shots` and `passes` extend their corresponding event rows. `event_360` stores available frames by event ID. |
| `analytics` | `player_match_stats` has one row per match, team, and appearing player. `team_match_stats` has one row per match and team. `player_stats` has one row per edition, team, and player. `team_stats` has one row per edition and team. Curated shot, pass, and timeline views expose event-grain data where needed. |
| `ai` | `documents` and `document_chunks` hold the knowledge corpus. `schema_embeddings` holds technical retrieval entries. `player_vectors` holds versioned playing-style vectors. `conversations` and `conversation_turns` hold chat history and final responses. |

`core.matches` belongs to a competition edition. `core.match_teams` supplies the match-to-team relationship and home/away roles. Lineups and player intervals link players to a match team. Events link to a match and its team where present, with optional actor and recipient IDs as applicable. Use provider-scoped keys for identity, with names and aliases available for search and display. Index the foreign keys and common edition, team, player, and match filters. Grant generated SQL access only to explicitly approved `analytics` relations.

### Metric contracts

Use one versioned catalog for dbt models, API metadata, schema RAG, and evaluation. Each metric defines inputs, grain, filters, unit, null handling, and display precision. Establish the following conventions before building leaderboard fixtures.

| Metric or dimension | Contract |
| --- | --- |
| Minutes and per-90 rates | Derive on-pitch time from appearance intervals under an explicit period and stoppage-time convention. Include extra time when in scope and exclude shootouts. Compute `90 × SUM(count) / SUM(minutes)` over the filtered sample. Zero eligible minutes yield a null rate. Expose the ranking minutes threshold. |
| Goals and xG | Aggregate available StatsBomb shot xG over eligible shots. Track penalties and shootout attempts explicitly, expose provenance and coverage, and define own-goal handling for each aggregate. Compute `goals − xG` at consistent scope. Label model-predicted xG as a separate metric. |
| Progression, chance creation, roles | Publish the distance and pitch-zone conventions for progressive passes, the completion and set-piece policies, the event links that count as chance creation, and the mapping from recorded positions to comparison roles. |
| Percentiles | Compare only eligible members of the same declared edition, role, and filter scope. Define tie handling and expose cohort size, feature direction, and minimum minutes. |
| Time and space | Preserve provider coordinates, period, and event order. Define a shared attacking-direction transformation for derived pitch plots. Distinguish regulation, extra time, and shootouts. Return null or an explicit coverage marker where observations are missing. |

For period filters, use eligible event rows and overlapping player intervals. For stage filters, aggregate the relevant match facts and recompute weighted rates and denominators.

## 5. Conversational request flow

```mermaid
flowchart TD
    A[Load session and validate turn] --> B[Resolve entities and effective filters]
    B --> C{Entities and scope resolved?}
    C -->|Needs clarification| K[Return clarification]
    C -->|Yes| D[Classify intent and plan tools]
    D -->|Quantitative| E[Retrieve schema and run validated SQL]
    D -->|Contextual| F[Retrieve knowledge evidence]
    D -->|Specialized| G[Run typed analytics tools]
    E --> H[Collect and verify tool results]
    F --> H
    G --> H
    H --> I{Sufficient evidence?}
    I -->|Yes| J[Synthesize cited answer and validate charts]
    I -->|Recoverable and within budget| D
    I -->|Evidence unavailable or budget exhausted| L[Return partial or unanswerable result]
```

Graph state carries `turn_id`, recent `messages`, resolved `entities`, effective `filters`, `intent`, planned tools, retrieved schema and document IDs, SQL candidates, query results, typed tool results, chart specifications, evidence references, errors, and remaining execution budgets. Persist the user turn, effective context, and validated final response in PostgreSQL. Keep intermediate rows and execution state scoped to the turn, with diagnostics in traces. On a follow-up such as “Now show only their knockout-stage performances,” carry forward the stored player IDs and comparison metrics and apply the new stage filter. Return candidates when a name or match is ambiguous and the choice would change the result.

One turn can use several routes. Independent tool calls may run concurrently within the inference and database limits. Calls with dependencies run after their inputs are validated. Limit graph iterations, repair attempts, and elapsed time. When a route fails, return supported findings with an explicit coverage note. Distinguish a valid empty result from a failed query, unavailable source, and an unresolved question.

### End-to-end examples

| User request | Expected behavior |
| --- | --- |
| “Which midfielders had the highest progressive passes per 90 minutes?” | Resolve the midfield role and metric definition. Query approved analytics relations, apply the published minutes threshold, and return ranked rates with minutes and a result reference. |
| “Compare Messi and Mbappé’s attacking contributions,” followed by “Now show only their knockout-stage performances.” | Resolve both players once, use shared metric definitions, and retain the IDs and metric selection on the follow-up. Recompute totals and rates from knockout matches. |
| “Which teams underperformed their expected goals the most?” | Rank teams by goals minus provider xG in ascending order. Show goals, xG, and the difference under the same scope. |
| “Generate a shot map for Argentina in the final.” | Resolve Argentina and the final’s match ID, call `generate_shot_map`, and bind a pitch chart to the returned shot dataset. |
| “Find players with similar playing styles to Modrić.” | Resolve the reference player, search eligible style vectors, and return ranked neighbors with the cohort and comparison features. |
| “Explain why Morocco was defensively successful using statistics and tactical analysis.” | Retrieve computed defensive metrics and attributable tactical passages. Cite both forms of evidence and acknowledge coverage gaps that limit the interpretation. |

## 6. Natural-language-to-SQL

1. Resolve player, team, and tournament references to canonical IDs. Build the effective stage, period, position, and minutes filters from the current turn and session context.
2. Retrieve relevant approved relations, their grain and join keys, metric definitions, and validated examples. Include edition scope and the required output columns in the generation prompt.
3. Have the LLM (`gpt-5-mini`) return a PostgreSQL candidate and typed bind values for resolved user inputs. Parse the entire candidate with SQLGlot and require a single read-only query. Check nested queries and CTEs as well as the outer statement. Enforce approved relations and functions, reject write-capable nodes and locking clauses, and use bound parameters for data values.
4. Execute inside a read-only transaction with a dedicated role that has narrow grants and a controlled search path. Enforce statement and turn deadlines, row and response-size limits, and deterministic ordering for ranked results. Report truncation explicitly.
5. Verify the returned schema, expected grain, filter scope, and applicable metric invariants. Preserve result metadata with the normalized question, metric version, dataset revision, and query result ID.
6. Permit a bounded correction attempt for eligible parse, binding, or result-shape failures. Give the model sanitized diagnostics and validate the replacement through the same gate. Fall back to clarification, a partial answer, or an unavailable result when execution cannot yield adequate evidence.

Keep the SQL execution role separate from ETL, retrieval indexing, and conversation writing roles. Tactical passages and user text enter the graph as data. Tool names, limits, database grants, and validation policy are set by application code.

## 7. Schema RAG and knowledge RAG

| | Schema RAG | Knowledge RAG |
| --- | --- | --- |
| Corpus | Approved relation definitions, columns, grains, joins, metric formulas, synonyms, and validated SQL examples. | Match reports, tactical analysis, player profiles, tournament material, and terminology. |
| Storage | `ai.schema_embeddings` with relation, metric, catalog version, and embedding model metadata. | `ai.documents` and `ai.document_chunks` with source and entity metadata, embeddings, and full-text search fields. |
| Retrieval | Embed the normalized question, boost resolved metric and entity terms, and include dependencies for selected joins. Compare this path with a full-schema prompt on the same evaluation set. | Apply relevant metadata filters, retrieve by vector and PostgreSQL full-text search, fuse candidate ranks, rerank with BGE-reranker, and return a bounded list of attributable passages. |
| Consumer | SQL generation and metric resolution. | Evidence for contextual explanations and citations. |

BGE-small via Sentence Transformers embeds both text corpora and incoming queries. Record embedding model identity, dimensionality, and corpus or catalog revision. Rebuild and switch indexes as a consistent version when any of these change. Numerical claims link to computed result IDs. Tactical interpretations link to relevant passages and indicate where the available evidence supports an interpretation rather than establishing a cause.

## 8. Deterministic tool contracts

Each tool accepts validated input, returns a typed result or typed failure, and records effective filters, dataset revision, and relevant metric or model versions. The graph selects tools. Python or SQL computes statistics.

| Tool | Inputs and result |
| --- | --- |
| `resolve_entity` | Name or alias plus edition and entity type → canonical ID or ranked candidate list. |
| `retrieve_schema` | Normalized question, metric terms, and catalog version → approved schema entries and examples. |
| `execute_sql` | Generated query candidate and bound values → validated rows and query provenance through the SQL gate. |
| `search_documents` | Question and resolved scope → ranked passages with document and chunk citation IDs. |
| `compare_players` | Player IDs, metrics, and shared filters → aligned totals, rates, denominators, and coverage. |
| `find_similar_players` | Reference player and eligible edition and role cohort → ranked neighbors with distances and feature metadata. |
| `generate_shot_map` | Match, team, player, and optional time filters → shot coordinates, outcomes, provider xG, and event IDs. |
| `generate_pass_network` | Match, team, and time window → player nodes positioned by eligible pass origins and directed completed-pass counts. Explicitly handle unknown recipients and apply the disclosed edge threshold. |
| `calculate_percentiles` | Metric, subject, and cohort filters → percentile, eligible cohort size, and comparison direction. |
| `create_chart` | Chart type, result ID, and field mapping → a validated visualization specification. |
| `predict_shot_xg` | Validated pre-shot features and model alias → probability, model version, and feature schema version. |

Build playing-style vectors from a fixed feature list of per-90 rates and shares. Fit standardization within the declared edition and role cohort, enforce the minutes threshold, and document missing-feature treatment. Store the feature order and scaler version with the vectors. Search eligible vectors by cosine similarity, exclude the reference player, and return the cohort and contributing features with the results.

## 9. API and visual response contracts

The following routes and message fields are proposed interfaces for the initial implementation. All IDs are stable within their declared namespace.

| Interface | Contract |
| --- | --- |
| `GET /api/v1/editions` | Available editions, dataset revisions, and feature coverage. |
| `GET /api/v1/players`, `GET /api/v1/teams`, `GET /api/v1/matches` | Paginated explorer collections with edition scope and deterministic ordering. Detail routes append the entity ID. |
| `GET /api/v1/matches/{match_id}/events` | Ordered, paginated events with optional period, team, and event-type filters. |
| `POST /api/v1/conversations` | Create a conversation scoped to the local session and selected edition. |
| `GET /api/v1/conversations/{id}` | Return persisted turns and complete assistant responses. |
| `POST /api/v1/conversations/{id}/turns` | Accept `client_turn_id`, `message`, and optional context. Return an SSE stream read by the frontend through a streaming fetch request. |

For each conversation, use the client turn ID to identify retries and allow one in-flight turn at a time. A duplicate completed turn returns its stored response. Return a conflict for a concurrent turn or for reuse of a turn ID with different input. Validate the session and request before opening the stream. Emit `turn_started` with the server turn ID, zero or more `progress` events, and exactly one terminal `response` or `error` event on an open stream. Chat may progressively show tool status. Persist validated final responses before delivering them. After disconnect, use conversation history to reconcile the turn ID and handle stale in-flight runs under the execution deadline. Use normal HTTP errors before streaming begins and structured stream errors after it begins.

The final response includes `status` (`answered`, `partial`, `clarification`, or `unanswerable`), Markdown answer text, effective filters, evidence references, result datasets, and chart specifications. A dataset declares its ID, typed columns, units, rows, and provenance. A chart references a dataset in the same response.

```json
{
  "type": "bar_chart",
  "title": "Expected goals by player",
  "data_source": "query_result_001",
  "x_key": "player_name",
  "y_key": "expected_goals"
}
```

Use a closed chart type registry for tables, bars, radar charts, scatter plots, shot maps, passing networks, timelines, and heatmaps. Validate chart-specific fields and referenced columns before streaming the final answer. Pitch datasets declare coordinate system and orientation. Network datasets declare node IDs, edge endpoints, and edge weights. The browser selects a predefined React component for each chart type and uses the associated validated dataset for interactions and accessible table views. Keep dataset and citation IDs stable within the stored turn.

## 10. Model inference and serving

| Model | Serving path | Use |
| --- | --- | --- |
| `gpt-5-mini` | OpenAI API | Intent routing, SQL generation, and response synthesis. Pin the exact model snapshot; eligible for complimentary daily tokens under OpenAI API data sharing. |
| BGE-small | Sentence Transformers behind BentoML | Offline corpus embedding and online query embedding. |
| BGE-reranker | BentoML | Online scoring of shortlisted knowledge passages. |
| Player similarity | Offline feature build and online pgvector search | Playing-style comparisons scoped to eligible players. |
| XGBoost | Dedicated FastAPI inference service, with batch use of the same artifact | Experimental shot-level xG predictions. |

The backend inference gateway owns typed model requests, model routing, per-service deadlines, concurrency limits, and request tracking. Batch offline embedding and feature jobs. Use bounded online batching where benchmarks justify it. Include the model, prompt or feature schema version, and applicable corpus revision in cache keys. Track model artifacts, parameters, and evaluation results in MLflow. Run the initial analyst with the OpenAI API and add the independent text and xG services as their features are introduced.

The analytics product uses provider xG for historical analysis. Treat XGBoost as an experimental estimate with its own provenance. Train on additional permitted historical shot data for a credible evaluation, reserve entire matches for validation and testing, and use only features available before the shot outcome. Measure calibration and probability error on held-out matches. The 64-match tournament serves as the application dataset and can be used as a held-out evaluation slice when the training data permits. General-purpose match outcome prediction is outside the initial scope.

## 11. Local operation and observability

Start PostgreSQL with pgvector and persistent storage, apply migrations, publish the validated tournament dataset, configure `OPENAI_API_KEY`, and start FastAPI and Next.js. Start Valkey and the additional serving and observability components through Compose as their features are enabled. Keep internal data stores private to the host or Compose network. Pin runtime dependencies, source revisions, and model artifacts per reproducible run.

Collect structured logs keyed by request, conversation turn, and trace IDs. Use Langfuse to inspect graph routing, retrieval, prompts, model calls, SQL validation, retries, and final evidence. Use Prometheus and Grafana to track API and tool latency, time to first stream event, end-to-end response time, model token throughput, SQL timeout and rejection rates, retrieval and cache behavior, and resource utilization. Keep metric labels low-cardinality and avoid storing credentials or raw user content in logs and metrics by default.

Keep database data and model artifacts in persistent local volumes or configured host paths. Back up conversations and any curated corpus inputs that cannot be regenerated. Track readiness of the published dataset and required dependencies, and surface optional feature outages to the UI.

## 12. Evaluation

Build a versioned benchmark of approximately 200 questions covering single-turn and multi-turn cases. Each fixture carries the dataset revision, applicable metric definitions, expected evidence or computed results, and acceptable tolerances. Ground numerical references in independently checked queries or calculations. Reserve held-out questions for final comparisons.

| Category | Expected check |
| --- | --- |
| Simple retrieval | Correct entity, statistic, and source. |
| Aggregation and complex SQL | Executable read-only SQL with expected result set, ordering where relevant, scope, and denominator. Include stage and period comparisons and join-grain checks. |
| Multi-tool | Required tools and dependencies are satisfied and combined evidence supports the final answer. |
| Knowledge RAG | Recall@K against relevant passages and citation support for generated claims. |
| Visualization | Valid chart schema, correct dataset binding, suitable fields, units, and spatial filters. |
| Unanswerable and ambiguous | Explicit evidence limits or clarification. Include out-of-scope facts, missing data, and invalid SQL candidates. |
| Conversational | Correct carryover of entities and metrics and correct application of new filters. |

Use Promptfoo for prompt and agent regression runs, deterministic assertions for values and chart contracts, and Langfuse traces to diagnose failures. Benchmark full-schema prompting against schema retrieval and test the effects of LLM size, SQL repair, hybrid retrieval, reranking, and parallel tool execution. Hold the data and test prompts constant per comparison. Record accuracy, retrieval quality, SQL success and retry rates, median and tail latency, throughput, and CPU, RAM, and GPU memory use where applicable. Report cold and warm runs separately.

## 13. Proposed monorepo layout

```text
.
├── frontend/            # Next.js app, components, visualizations
├── backend/             # FastAPI, LangGraph, tools, RAG, SQL, and services
│   ├── api/
│   ├── agents/          # graph.py, state.py, nodes/, prompts/
│   ├── tools/
│   ├── rag/
│   ├── sql/
│   └── services/
├── data/                # ingestion/, transformations/, raw/, dbt/
├── ml/                  # training/, inference/, embeddings/, models/
├── evaluation/          # datasets/, sql_tests/, rag_tests/, agent_tests/
├── infrastructure/      # docker/, prometheus/, grafana/
├── tests/
├── docker-compose.yml
├── README.md
└── ARCHITECTURE.md
```

The ingestion job accepts a configured source directory and can read the existing snapshot in place. Use GitHub for source control when the monorepo is initialized. Track pipeline code, data manifests, and model references alongside the application. Store local data copies, generated artifacts, and weights outside source control as appropriate.

## 14. Implementation sequence

| Phase | Deliverable and completion condition |
| --- | --- |
| 1. Data foundation | Import the pinned edition, publish tested `core` and `analytics` relations, and independently reconcile representative player and team statistics. The first import can use Python and Pandas. |
| 2. Conversational SQL analyst | Run LangGraph with the OpenAI API (`gpt-5-mini`), full approved schema context, bounded SQL repair, validated read-only execution, and persisted conversational filters. Pass reference SQL and rejection cases. |
| 3. Website and visual responses | Deliver chat and player, team, and match explorers. Verify the REST and SSE paths with validated tables and charts. |
| 4. Retrieval | Add schema embeddings and a curated tactical corpus, hybrid search, reranking, and citation checks. Benchmark against the simpler retrieval baselines. |
| 5. Specialized tools | Deliver shot maps, passing networks, comparisons, percentiles, and playing-style similarity. Verify representative outputs against match events and cohort fixtures. |
| 6. Model serving and observability | Add versioned text and xG model services, the inference gateway, cache, and metrics. Verify resource usage and behavior during service failures. |
| 7. Evaluation and optimization | Run the full benchmark, compare accuracy and resource use across configurations, and use the results to select local defaults. Add fixtures alongside earlier phases as the relevant contracts are built. |

The initial deployment boundary is Docker Compose on a single machine with batch ingestion. Revisit Kubernetes, Spark, Kafka, and Airflow only if later requirements introduce measured scaling, live-streaming, or orchestration needs. Adding a competition edition should primarily require a source adapter or configuration entry, coverage validation, and refreshed analytics and retrieval indexes.
