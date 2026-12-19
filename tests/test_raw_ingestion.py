"""Tests for raw schema migrations and PostgreSQL snapshot loading."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pytest
from unittest.mock import MagicMock, patch

from data.ingestion.db import resolve_dsn
from data.ingestion.load_raw import DEFAULT_SOURCE_DIR, discover_snapshot, load_raw_snapshot
from data.ingestion.migrate import apply_migrations


def _write_synthetic_snapshot(root: Path, include_360: bool = True) -> None:
    (root / "matches" / "43").mkdir(parents=True, exist_ok=True)
    (root / "events").mkdir(parents=True, exist_ok=True)
    (root / "lineups").mkdir(parents=True, exist_ok=True)
    (root / "three-sixty").mkdir(parents=True, exist_ok=True)

    manifest = {
        "competition_id": 43,
        "season_id": 106,
        "match_count": 1,
        "team_count": 2,
        "missing_360_match_ids": [] if include_360 else [1001],
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    matches = [
        {
            "match_id": 1001,
            "match_date": "2022-12-18",
            "home_team": {"home_team_id": 1, "home_team_name": "Argentina"},
            "away_team": {"away_team_id": 2, "away_team_name": "France"},
            "home_score": 3,
            "away_score": 3,
        }
    ]
    (root / "matches" / "43" / "106.json").write_text(
        json.dumps(matches), encoding="utf-8"
    )
    (root / "events" / "1001.json").write_text('[{"id": "e1"}]', encoding="utf-8")
    (root / "lineups" / "1001.json").write_text('[{"team_id": 1}]', encoding="utf-8")
    if include_360:
        (root / "three-sixty" / "1001.json").write_text(
            '[{"event_uuid": "e1"}]', encoding="utf-8"
        )


class TestResolveDsn(unittest.TestCase):
    def test_prefers_explicit_arg_then_env_then_dotenv(self) -> None:
        with TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                'DATABASE_URL="postgresql://user:pass@localhost:5432/soccer"\n',
                encoding="utf-8",
            )
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(
                    resolve_dsn(env_file=env_file),
                    "postgresql://user:pass@localhost:5432/soccer",
                )
            with patch.dict(
                os.environ,
                {"DATABASE_URL": "postgresql://env@localhost:5432/soccer"},
                clear=True,
            ):
                self.assertEqual(
                    resolve_dsn(env_file=env_file),
                    "postgresql://env@localhost:5432/soccer",
                )
                self.assertEqual(
                    resolve_dsn(dsn="postgresql://cli@localhost:5432/soccer", env_file=env_file),
                    "postgresql://cli@localhost:5432/soccer",
                )

    def test_raises_when_missing(self) -> None:
        with TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ValueError):
                    resolve_dsn(env_file=Path(tmp) / "missing.env")


class TestDiscoverSnapshot(unittest.TestCase):
    def test_synthetic_snapshot_deterministic_revision(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_snapshot(root, include_360=True)
            snap_a = discover_snapshot(root)
            snap_b = discover_snapshot(root)
            self.assertEqual(snap_a.source_revision, snap_b.source_revision)
            self.assertTrue(snap_a.source_revision.startswith("c43-s106-"))
            self.assertEqual(len(snap_a.matches), 1)
            self.assertEqual(len(snap_a.payloads["events"]), 1)
            self.assertEqual(len(snap_a.payloads["lineups"]), 1)
            self.assertEqual(len(snap_a.payloads["three_sixty"]), 1)

    def test_allows_declared_missing_360(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_snapshot(root, include_360=False)
            snap = discover_snapshot(root)
            self.assertEqual(len(snap.payloads["three_sixty"]), 0)

    def test_rejects_undeclared_missing_file(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_snapshot(root, include_360=True)
            (root / "events" / "1001.json").unlink()
            with self.assertRaises(FileNotFoundError):
                discover_snapshot(root)

    @pytest.mark.integration
    @unittest.skipUnless(
        (DEFAULT_SOURCE_DIR / "manifest.json").is_file(),
        "Local World Cup 2022 raw snapshot not present",
    )
    def test_real_world_cup_snapshot_discovery(self) -> None:
        snap = discover_snapshot(DEFAULT_SOURCE_DIR)
        self.assertEqual(snap.competition_id, 43)
        self.assertEqual(snap.season_id, 106)
        self.assertEqual(len(snap.matches), 64)
        self.assertEqual(len(snap.payloads["events"]), 64)
        self.assertEqual(len(snap.payloads["lineups"]), 64)
        self.assertEqual(len(snap.payloads["three_sixty"]), 64)


class TestMigrationsAndLoader(unittest.TestCase):
    def test_apply_migrations_skips_matching_and_rejects_modified(self) -> None:
        with TemporaryDirectory() as tmp:
            mig_dir = Path(tmp)
            sql_file = mig_dir / "001_init.sql"
            sql_file.write_text("CREATE SCHEMA IF NOT EXISTS raw;", encoding="utf-8")

            mock_cur = MagicMock()
            mock_cur.fetchone.return_value = None
            mock_conn = MagicMock()
            mock_conn.__enter__.return_value = mock_conn
            mock_conn.cursor.return_value.__enter__.return_value = mock_cur

            with patch("data.ingestion.migrate.psycopg.connect", return_value=mock_conn):
                applied = apply_migrations("postgresql://test", mig_dir)
            self.assertEqual(applied, ["001_init.sql"])

            mock_cur.fetchone.return_value = ("wrong-sha",)
            with patch("data.ingestion.migrate.psycopg.connect", return_value=mock_conn):
                with self.assertRaises(ValueError):
                    apply_migrations("postgresql://test", mig_dir)

    def test_load_raw_snapshot_writes_batch_and_payload_tables(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_synthetic_snapshot(root, include_360=True)

            mock_cur = MagicMock()
            mock_conn = MagicMock()
            mock_conn.__enter__.return_value = mock_conn
            mock_conn.cursor.return_value.__enter__.return_value = mock_cur

            with patch("data.ingestion.load_raw.psycopg.connect", return_value=mock_conn):
                summary = load_raw_snapshot(
                    dsn="postgresql://test",
                    source_dir=root,
                    source_revision="rev-test",
                )

            self.assertEqual(summary.source_revision, "rev-test")
            self.assertEqual(summary.matches_loaded, 1)
            self.assertEqual(summary.events_loaded, 1)
            self.assertEqual(summary.lineups_loaded, 1)
            self.assertEqual(summary.three_sixty_loaded, 1)
            # 2 execute calls (batch insert + batch complete) and 4 executemany calls (matches + 3 payload tables)
            self.assertEqual(mock_cur.execute.call_count, 2)
            self.assertEqual(mock_cur.executemany.call_count, 4)
            mock_conn.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
