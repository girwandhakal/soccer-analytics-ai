"""Apply numbered SQL migrations in order and record their checksums."""

import argparse
import hashlib
from pathlib import Path

import psycopg

from data.ingestion.db import PROJECT_ROOT, resolve_dsn


DEFAULT_MIGRATIONS_DIR = PROJECT_ROOT / "data" / "migrations"


def apply_migrations(dsn: str, migrations_dir: Path = DEFAULT_MIGRATIONS_DIR) -> list[str]:
    """Apply pending *.sql files in migrations_dir and return applied filenames."""
    if not migrations_dir.is_dir():
        raise FileNotFoundError(f"Migrations directory not found: {migrations_dir}")

    migration_files = sorted(migrations_dir.glob("*.sql"))
    applied: list[str] = []

    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS raw;")
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS raw.schema_migrations (
                    filename text PRIMARY KEY,
                    sha256 text NOT NULL,
                    applied_at timestamptz NOT NULL DEFAULT now()
                );
                """
            )
        conn.commit()

        for path in migration_files:
            sql_text = path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql_text.encode("utf-8")).hexdigest()

            with conn.cursor() as cur:
                cur.execute(
                    "SELECT sha256 FROM raw.schema_migrations WHERE filename = %s;",
                    (path.name,),
                )
                row = cur.fetchone()
                if row is not None:
                    if row[0] != checksum:
                        raise ValueError(
                            f"Migration {path.name} was modified after being applied."
                        )
                    continue

                cur.execute(sql_text)
                cur.execute(
                    "INSERT INTO raw.schema_migrations (filename, sha256) VALUES (%s, %s);",
                    (path.name, checksum),
                )
            conn.commit()
            applied.append(path.name)

    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dsn", default=None, help="PostgreSQL DSN (defaults to DATABASE_URL)")
    parser.add_argument(
        "--migrations-dir",
        type=Path,
        default=DEFAULT_MIGRATIONS_DIR,
        help="Directory containing ordered *.sql migration files",
    )
    args = parser.parse_args(argv)

    try:
        dsn = resolve_dsn(args.dsn)
        applied = apply_migrations(dsn, args.migrations_dir)
    except (OSError, ValueError, psycopg.Error) as error:
        parser.exit(1, f"Migration failed: {error}\n")

    if applied:
        print(f"Applied {len(applied)} migration(s): {', '.join(applied)}")
    else:
        print("No pending migrations.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
