# Changelog

## 2026-12-08 17:18 (-06:00) — Phase 1 (Gold): Analytics Schema, Metric Catalog & Core-to-Analytics Build (#7)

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

## 2026-12-08 13:50 (-06:00) — Phase 1 (Silver): Core PostgreSQL Schema & Raw-to-Core Normalization (#5)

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
- **360 coordinate bounds:** Omitted `[0, 120] × [0, 80]` check constraints on `core.event_360` because `31,638` valid off-pitch broadcast points exist, while enforcing pitch bounds on `core.events`, `core.shots`, and `core.passes`.
- **Idempotent atomic reload:** Used a single transaction with `TRUNCATE ... CASCADE` + `executemany` (small tables) + PostgreSQL `COPY` (large tables) so reloads are fast, leave no stale rows, and roll back cleanly on error.
