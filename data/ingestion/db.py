"""Shared PostgreSQL connection helpers for ingestion scripts."""

import os
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


def _read_env_var(env_file: Path, key: str) -> str | None:
    if not env_file.is_file():
        return None
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        if name.strip() == key:
            return value.strip().strip('"').strip("'")
    return None


def resolve_dsn(dsn: str | None = None, env_file: Path = DEFAULT_ENV_FILE) -> str:
    """Resolve the PostgreSQL DSN from an argument, environment, or .env file."""
    resolved = dsn or os.environ.get("DATABASE_URL") or _read_env_var(env_file, "DATABASE_URL")
    if not resolved:
        raise ValueError(
            "PostgreSQL connection string not found. Pass --dsn or set DATABASE_URL."
        )
    return resolved
