"""Database engine and schema migrations.

Migrations are plain, versioned SQL files shipped inside the package
(``pdip/migrations/V###__name.sql``). Each one is applied once, in order, inside a
transaction, and recorded in ``ops.schema_migrations`` together with a checksum so that
edits to an already-applied migration are detected instead of silently ignored.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from importlib import resources

from sqlalchemy import Engine, create_engine, text

from pdip.config import Settings, get_settings
from pdip.logs import get_logger

log = get_logger(__name__)

_MIGRATION_NAME = re.compile(r"^V(\d{3})__([a-z0-9_]+)\.sql$")


def make_engine(settings: Settings | None = None) -> Engine:
    settings = settings or get_settings()
    return create_engine(settings.sqlalchemy_url(), pool_pre_ping=True, future=True)


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str

    @property
    def checksum(self) -> str:
        return hashlib.sha256(self.sql.encode()).hexdigest()


class MigrationError(RuntimeError):
    pass


def discover_migrations() -> list[Migration]:
    migrations = []
    for entry in resources.files("pdip.migrations").iterdir():
        match = _MIGRATION_NAME.match(entry.name)
        if match:
            migrations.append(
                Migration(int(match.group(1)), match.group(2), entry.read_text(encoding="utf-8"))
            )
    migrations.sort(key=lambda m: m.version)
    versions = [m.version for m in migrations]
    if len(versions) != len(set(versions)):
        raise MigrationError(f"Duplicate migration versions: {versions}")
    return migrations


def migrate(engine: Engine) -> list[int]:
    """Apply pending migrations. Returns the versions that were applied."""
    with engine.begin() as conn:
        # Serialise concurrent migrators (e.g. several containers starting at once).
        conn.execute(text("SELECT pg_advisory_xact_lock(724001)"))
        conn.execute(text("CREATE SCHEMA IF NOT EXISTS ops"))
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ops.schema_migrations (
                    version     integer PRIMARY KEY,
                    name        text        NOT NULL,
                    checksum    text        NOT NULL,
                    applied_at  timestamptz NOT NULL DEFAULT now()
                )
                """
            )
        )
        applied = {
            row.version: row.checksum
            for row in conn.execute(text("SELECT version, checksum FROM ops.schema_migrations"))
        }
        newly_applied: list[int] = []
        for migration in discover_migrations():
            if migration.version in applied:
                if applied[migration.version] != migration.checksum:
                    raise MigrationError(
                        f"Migration V{migration.version:03d} was modified after being applied. "
                        "Create a new migration instead of editing an existing one."
                    )
                continue
            log.info("applying_migration", version=migration.version, name=migration.name)
            conn.exec_driver_sql(migration.sql)
            conn.execute(
                text(
                    "INSERT INTO ops.schema_migrations (version, name, checksum) "
                    "VALUES (:v, :n, :c)"
                ),
                {"v": migration.version, "n": migration.name, "c": migration.checksum},
            )
            newly_applied.append(migration.version)
    return newly_applied
