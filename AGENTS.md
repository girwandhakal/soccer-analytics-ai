# Soccer Analytics AI

This repository builds an analytics platform for the 2022 FIFA World Cup using StatsBomb Open Data. Consult [ARCHITECTURE.md](ARCHITECTURE.md) when changing the data model, pipeline, service boundaries, or implementation sequence.

## Raw data

- When unsure about a raw field, file layout, join key, or data convention, read [the World Cup 2022 raw-data README](data/raw/world-cup-2022/README.md) before writing queries or changing ingestion.
- If the local raw-data README is missing, consult the upstream StatsBomb README and documentation under `open-data-master/open-data-master/`.
- Keep `open-data-master/` and `data/raw/` out of Git. Check the staged files before committing ingestion or documentation changes.

## Branches and pull requests

For each significant code change, including a new feature, substantive bug fix, refactor, or schema change:

1. Create a dedicated branch from `main` before making changes. Use a lowercase, hyphenated name with a prefix such as `feat/player-explorer`, `fix/match-score-aggregation`, or `refactor/event-ingestion`.
2. Keep the branch focused on one change. Preserve any existing local work and run checks that exercise the changed behavior.
3. Push the branch and open a pull request targeting `main` for review. Include what changed, why it changed, and how you verified it. Request review before merging.
