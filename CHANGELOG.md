# Changelog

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
