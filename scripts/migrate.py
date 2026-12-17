import hashlib
import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
MIGRATIONS_DIR = ROOT / "migrations"


def migrate() -> None:
    load_dotenv(ROOT / ".env")
    database_url = os.getenv("DIRECT_DATABASE_URL")
    if not database_url:
        raise RuntimeError("DIRECT_DATABASE_URL must be configured for migrations")

    with psycopg.connect(database_url) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                checksum TEXT NOT NULL,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        for migration_path in sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9]_*.sql")):
            sql = migration_path.read_text(encoding="utf-8")
            checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
            applied = connection.execute(
                "SELECT checksum FROM schema_migrations WHERE version = %s",
                (migration_path.name,),
            ).fetchone()
            if applied is not None:
                if applied[0] != checksum:
                    raise RuntimeError(f"Applied migration was modified: {migration_path.name}")
                continue

            with connection.transaction():
                connection.execute(sql)
                connection.execute(
                    "INSERT INTO schema_migrations (version, checksum) VALUES (%s, %s)",
                    (migration_path.name, checksum),
                )
            print(f"Applied {migration_path.name}")


if __name__ == "__main__":
    migrate()
