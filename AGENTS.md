# Soccer Analytics AI

This repository builds an analytics platform for the 2022 FIFA World Cup using StatsBomb Open Data. Consult [ARCHITECTURE.md](ARCHITECTURE.md) when changing the data model, pipeline, service boundaries, or implementation sequence.

## Raw data

- When unsure about a raw field, file layout, join key, or data convention, read [the World Cup 2022 raw-data README](data/raw/world-cup-2022/README.md) before writing queries or changing ingestion.
- If the local raw-data README is missing, consult the upstream StatsBomb README and documentation under `open-data-master/open-data-master/`.
- Keep `open-data-master/` and `data/raw/` out of Git. Check the staged files before committing ingestion or documentation changes.

## Code comments

- Always write short, natural code comments for non-obvious coding logic (such as why a particular approach is taken, edge cases, or invariants) instead of restating what the code already shows.

## Frontend design

- Always apply [frontend-design](.agents/skills/frontend-design/SKILL.md) whenever making substantive changes to the frontend.

## Review after coding

After every code change, including notebook code, use both skills in this order before finishing or committing.

1. Apply [deslop](.agents/skills/deslop/SKILL.md) to the diff and make any needed cleanup.
2. Apply [thermo-nuclear-code-quality-review](.agents/skills/thermo-nuclear-code-quality-review/SKILL.md) to the resulting diff. Fix issues within scope and rerun the relevant checks.

## Planning and specs

When asked to create an implementation plan for a task or feature:

1. Create a GitHub issue as a high-level ticket summarizing the goal, scope, and acceptance criteria. Keep detailed implementation checklists and technical breakdowns out of the issue body.
2. Apply [write-spec](.agents/skills/write-spec/SKILL.md) to write the detailed specification in `docs/specs/issue-<number>.md` (using the created GitHub issue number).
3. Link `docs/specs/issue-<number>.md` from the GitHub issue, and verify both follow [write-spec](.agents/skills/write-spec/SKILL.md).

## Branches and pull requests

For each significant code change, including a new feature, substantive bug fix, refactor, or schema change:

1. Create a dedicated branch from `main` before making changes. Use a lowercase, hyphenated name with a prefix such as `feat/player-explorer`, `fix/match-score-aggregation`, or `refactor/event-ingestion`.
2. Keep the branch focused on one change. Preserve any existing local work and run checks that exercise the changed behavior.
3. Push the branch and open a pull request targeting `main` for review. Include what changed, why it changed, and how you verified it. If the PR comes from an issue, link the issue using a closing keyword (such as `Closes #<number>`) so that it closes automatically when merged into `main`. Request review before merging.

## Changelog

When merging a major feature or significant change into `main`:

- Add a timestamped entry to `CHANGELOG.md` explaining:
  - What changed
  - Why the change was made
  - Key design or implementation choices made
- Do not add changelog entries for minor maintenance such as linting fixes, formatting, or small checks.
