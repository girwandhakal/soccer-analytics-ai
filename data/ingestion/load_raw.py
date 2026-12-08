"""Load the extracted StatsBomb 2022 World Cup JSON snapshot into PostgreSQL raw tables."""

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg import sql

from data.ingestion.db import PROJECT_ROOT, resolve_dsn
from data.ingestion.migrate import DEFAULT_MIGRATIONS_DIR, apply_migrations


DEFAULT_SOURCE_DIR = PROJECT_ROOT / "data" / "raw" / "world-cup-2022"
PAYLOAD_TABLES: tuple[tuple[str, str], ...] = (
    ("events", "events"),
    ("lineups", "lineups"),
    ("three-sixty", "three_sixty"),
)


@dataclass(frozen=True)
class PayloadFile:
    match_id: int
    relative_path: str
    sha256: str
    raw_json: str


@dataclass(frozen=True)
class RawSnapshot:
    competition_id: int
    season_id: int
    source_revision: str
    manifest_json: str
    matches_relative_path: str
    matches_sha256: str
    matches: list[dict]
    payloads: dict[str, list[PayloadFile]]


@dataclass(frozen=True)
class LoadSummary:
    batch_id: UUID
    source_revision: str
    matches_loaded: int
    events_loaded: int
    lineups_loaded: int
    three_sixty_loaded: int


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def discover_snapshot(
    source_dir: Path, source_revision: str | None = None
) -> RawSnapshot:
    """Validate and stage all raw JSON payloads for a tournament snapshot."""
    manifest_path = source_dir / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    competition_id = manifest["competition_id"]
    season_id = manifest["season_id"]
    expected_matches = manifest["match_count"]
    expected_teams = manifest["team_count"]
    missing_360 = set(manifest.get("missing_360_match_ids", []))

    matches_rel = Path("matches") / str(competition_id) / f"{season_id}.json"
    matches_path = source_dir / matches_rel
    if not matches_path.is_file():
        raise FileNotFoundError(f"Match index not found: {matches_path}")

    matches_bytes = matches_path.read_bytes()
    matches = json.loads(matches_bytes)
    match_ids = [match["match_id"] for match in matches]
    if any(type(match_id) is not int or match_id <= 0 for match_id in match_ids):
        raise ValueError("Match index contains an invalid match_id.")
    if len(match_ids) != expected_matches or len(set(match_ids)) != expected_matches:
        raise ValueError(
            f"Expected {expected_matches} unique matches, found {len(set(match_ids))}."
        )

    team_ids = {
        match[side][f"{side}_id"]
        for match in matches
        for side in ("home_team", "away_team")
    }
    if len(team_ids) != expected_teams:
        raise ValueError(f"Expected {expected_teams} teams, found {len(team_ids)}.")

    matches_sha256 = _sha256_bytes(matches_bytes)
    file_hashes: list[tuple[str, str]] = [
        ("manifest.json", _sha256_bytes(manifest_bytes)),
        (matches_rel.as_posix(), matches_sha256),
    ]
    payloads: dict[str, list[PayloadFile]] = {table: [] for _, table in PAYLOAD_TABLES}

    for match_id in sorted(match_ids):
        for folder, table in PAYLOAD_TABLES:
            rel_path = Path(folder) / f"{match_id}.json"
            full_path = source_dir / rel_path
            if not full_path.is_file():
                if table == "three_sixty" and match_id in missing_360:
                    continue
                raise FileNotFoundError(f"Missing required raw file: {full_path}")

            raw_bytes = full_path.read_bytes()
            file_sha = _sha256_bytes(raw_bytes)
            rel_posix = rel_path.as_posix()
            file_hashes.append((rel_posix, file_sha))
            payloads[table].append(
                PayloadFile(
                    match_id=match_id,
                    relative_path=rel_posix,
                    sha256=file_sha,
                    raw_json=raw_bytes.decode("utf-8"),
                )
            )

    if source_revision is None:
        digest = hashlib.sha256()
        for rel_posix, file_sha in sorted(file_hashes):
            digest.update(f"{rel_posix}:{file_sha}\n".encode("utf-8"))
        source_revision = f"c{competition_id}-s{season_id}-{digest.hexdigest()[:12]}"

    return RawSnapshot(
        competition_id=competition_id,
        season_id=season_id,
        source_revision=source_revision,
        manifest_json=manifest_bytes.decode("utf-8"),
        matches_relative_path=matches_rel.as_posix(),
        matches_sha256=matches_sha256,
        matches=matches,
        payloads=payloads,
    )


def load_raw_snapshot(
    dsn: str,
    source_dir: Path = DEFAULT_SOURCE_DIR,
    source_revision: str | None = None,
    apply_migrations_first: bool = False,
    migrations_dir: Path = DEFAULT_MIGRATIONS_DIR,
) -> LoadSummary:
    """Load a validated raw snapshot into PostgreSQL raw.* tables idempotently."""
    if apply_migrations_first:
        apply_migrations(dsn, migrations_dir)

    snapshot = discover_snapshot(source_dir, source_revision=source_revision)
    batch_id = uuid4()

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO raw.ingestion_batches (
                    batch_id, competition_id, season_id, source_revision, manifest, status
                )
                VALUES (%s, %s, %s, %s, %s::jsonb, 'running');
                """,
                (
                    batch_id,
                    snapshot.competition_id,
                    snapshot.season_id,
                    snapshot.source_revision,
                    snapshot.manifest_json,
                ),
            )

            match_rows = [
                (
                    match["match_id"],
                    snapshot.source_revision,
                    batch_id,
                    snapshot.competition_id,
                    snapshot.season_id,
                    snapshot.matches_relative_path,
                    snapshot.matches_sha256,
                    json.dumps(match, ensure_ascii=False),
                )
                for match in snapshot.matches
            ]
            cur.executemany(
                """
                INSERT INTO raw.matches (
                    match_id, source_revision, batch_id, competition_id, season_id,
                    file_path, payload_sha256, payload
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT (match_id, source_revision) DO UPDATE SET
                    batch_id = EXCLUDED.batch_id,
                    file_path = EXCLUDED.file_path,
                    payload_sha256 = EXCLUDED.payload_sha256,
                    payload = EXCLUDED.payload,
                    ingested_at = now();
                """,
                match_rows,
            )

            for _, table in PAYLOAD_TABLES:
                upsert_query = sql.SQL(
                    """
                    INSERT INTO {table} (
                        match_id, source_revision, batch_id, file_path, payload_sha256, payload
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (match_id, source_revision) DO UPDATE SET
                        batch_id = EXCLUDED.batch_id,
                        file_path = EXCLUDED.file_path,
                        payload_sha256 = EXCLUDED.payload_sha256,
                        payload = EXCLUDED.payload,
                        ingested_at = now();
                    """
                ).format(table=sql.Identifier("raw", table))

                rows = [
                    (
                        item.match_id,
                        snapshot.source_revision,
                        batch_id,
                        item.relative_path,
                        item.sha256,
                        item.raw_json,
                    )
                    for item in snapshot.payloads[table]
                ]
                cur.executemany(upsert_query, rows)

            cur.execute(
                """
                UPDATE raw.ingestion_batches
                SET status = 'completed', completed_at = now()
                WHERE batch_id = %s;
                """,
                (batch_id,),
            )
        conn.commit()

    return LoadSummary(
        batch_id=batch_id,
        source_revision=snapshot.source_revision,
        matches_loaded=len(snapshot.matches),
        events_loaded=len(snapshot.payloads["events"]),
        lineups_loaded=len(snapshot.payloads["lineups"]),
        three_sixty_loaded=len(snapshot.payloads["three_sixty"]),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=DEFAULT_SOURCE_DIR,
        help="Extracted raw tournament directory (defaults to data/raw/world-cup-2022)",
    )
    parser.add_argument(
        "--source-revision",
        default=None,
        help="Optional explicit source revision identifier (defaults to content hash)",
    )
    parser.add_argument("--dsn", default=None, help="PostgreSQL DSN (defaults to DATABASE_URL)")
    parser.add_argument(
        "--migrate",
        action="store_true",
        help="Apply pending SQL migrations before loading",
    )
    args = parser.parse_args(argv)

    try:
        dsn = resolve_dsn(args.dsn)
        summary = load_raw_snapshot(
            dsn=dsn,
            source_dir=args.source_dir,
            source_revision=args.source_revision,
            apply_migrations_first=args.migrate,
        )
    except (OSError, ValueError, KeyError, TypeError, psycopg.Error) as error:
        parser.exit(1, f"Raw load failed: {error}\n")

    print(f"Batch ID:        {summary.batch_id}")
    print(f"Source revision: {summary.source_revision}")
    print(f"raw.matches:     {summary.matches_loaded}")
    print(f"raw.events:      {summary.events_loaded}")
    print(f"raw.lineups:     {summary.lineups_loaded}")
    print(f"raw.three_sixty: {summary.three_sixty_loaded}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
