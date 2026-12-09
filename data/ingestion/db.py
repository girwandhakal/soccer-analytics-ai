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


def resolve_env(
    key: str,
    default: str | None = None,
    env_file: Path = DEFAULT_ENV_FILE,
) -> str | None:
    """Resolve a configuration value from environment variables or .env."""
    return os.environ.get(key) or _read_env_var(env_file, key) or default


def resolve_dsn(dsn: str | None = None, env_file: Path = DEFAULT_ENV_FILE) -> str:
    """Resolve the PostgreSQL DSN from an argument, environment, or .env file."""
    resolved = dsn or resolve_env("DATABASE_URL", env_file=env_file)
    if not resolved:
        raise ValueError(
            "PostgreSQL connection string not found. Pass --dsn or set DATABASE_URL."
        )
    return resolved


def resolve_analyst_dsn(
    dsn: str | None = None, env_file: Path = DEFAULT_ENV_FILE
) -> str:
    """Resolve the analyst DSN, preferring ANALYST_DATABASE_URL over DATABASE_URL."""
    resolved = (
        dsn
        or resolve_env("ANALYST_DATABASE_URL", env_file=env_file)
        or resolve_env("DATABASE_URL", env_file=env_file)
    )
    if not resolved:
        raise ValueError(
            "PostgreSQL connection string not found. Set ANALYST_DATABASE_URL or DATABASE_URL."
        )
    return resolved
