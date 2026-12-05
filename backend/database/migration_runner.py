
import hashlib
import re
import time

from pathlib import Path

from sqlalchemy import text

from backend.database.connection import engine


MIGRATIONS_DIR = Path(__file__).parent / "migrations"

MIGRATION_PATTERN = re.compile(
    r"^(\d{4,})_([a-z0-9_]+)\.sql$"
)

MIGRATION_LOCK_ID = 73510261


def calculate_checksum(content: str) -> str:
    """Generate SHA-256 checksum for migration content."""

    return hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()


def initialize_migration_tracking():
    """
    Initialize application migration tracking.

    Existing database is recorded as a baseline.
    Legacy unversioned migrations are not executed.
    """

    with engine.begin() as connection:

        connection.execute(
            text("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(100) PRIMARY KEY,
                    migration_name VARCHAR(255) NOT NULL,
                    checksum VARCHAR(128) NOT NULL,
                    applied_at TIMESTAMPTZ NOT NULL
                        DEFAULT CURRENT_TIMESTAMP,
                    execution_time_ms INTEGER NOT NULL DEFAULT 0
                )
            """)
        )

        connection.execute(
            text("""
                CREATE INDEX IF NOT EXISTS
                ix_schema_migrations_applied_at
                ON schema_migrations(applied_at)
            """)
        )

        connection.execute(
            text("""
                INSERT INTO schema_migrations (
                    version,
                    migration_name,
                    checksum,
                    execution_time_ms
                )
                VALUES (
                    '000_baseline',
                    'Existing Pharmaceutical Supply Chain Database',
                    'BASELINE_EXISTING_SCHEMA',
                    0
                )
                ON CONFLICT (version) DO NOTHING
            """)
        )

    return {
        "status": "READY",
        "table": "schema_migrations",
    }


def discover_migrations():
    """Discover only numbered application migrations."""

    migrations = []

    if not MIGRATIONS_DIR.exists():
        return migrations

    for file_path in MIGRATIONS_DIR.glob("*.sql"):

        match = MIGRATION_PATTERN.match(file_path.name)

        if not match:
            continue

        version = match.group(1)
        migration_name = match.group(2)

        content = file_path.read_text(
            encoding="utf-8"
        )

        migrations.append({
            "version": version,
            "name": migration_name,
            "path": file_path,
            "content": content,
            "checksum": calculate_checksum(content),
        })

    migrations.sort(
        key=lambda item: int(item["version"])
    )

    versions = [
        migration["version"]
        for migration in migrations
    ]

    if len(versions) != len(set(versions)):
        raise RuntimeError(
            "Duplicate migration versions detected."
        )

    return migrations


def get_applied_migrations():
    """Retrieve previously applied migration versions."""

    with engine.connect() as connection:

        rows = connection.execute(
            text("""
                SELECT version, checksum
                FROM schema_migrations
            """)
        ).mappings().all()

    return {
        row["version"]: row["checksum"]
        for row in rows
    }


def execute_migration_sql(connection, sql_content: str):
    """
    Execute a complete PostgreSQL migration script.

    Psycopg 3 executes the complete script using
    prepare=False. This supports PostgreSQL DO blocks
    without unsafe semicolon splitting.

    The surrounding SQLAlchemy transaction controls
    commit and rollback.
    """

    if re.search(
        r"^\s*(BEGIN|COMMIT|ROLLBACK)\s*;",
        sql_content,
        re.IGNORECASE | re.MULTILINE,
    ):
        raise RuntimeError(
            "Migration SQL must not contain BEGIN, COMMIT "
            "or ROLLBACK. The runner manages transactions."
        )

    driver_connection = (
        connection.connection.driver_connection
    )

    with driver_connection.cursor() as cursor:
        cursor.execute(
            sql_content,
            prepare=False,
        )


def apply_migration(migration):
    """Apply one migration and record it atomically."""

    start_time = time.perf_counter()

    with engine.begin() as connection:

        # Serialize migration execution across processes.
        connection.execute(
            text(
                "SELECT pg_advisory_xact_lock(:lock_id)"
            ),
            {"lock_id": MIGRATION_LOCK_ID},
        )

        existing = connection.execute(
            text("""
                SELECT checksum
                FROM schema_migrations
                WHERE version = :version
            """),
            {"version": migration["version"]},
        ).scalar_one_or_none()

        if existing is not None:

            if existing != migration["checksum"]:
                raise RuntimeError(
                    "Migration checksum mismatch: "
                    f"{migration['version']}"
                )

            return {
                "version": migration["version"],
                "status": "ALREADY_APPLIED",
            }

        execute_migration_sql(
            connection,
            migration["content"],
        )

        execution_time = int(
            (time.perf_counter() - start_time) * 1000
        )

        connection.execute(
            text("""
                INSERT INTO schema_migrations (
                    version,
                    migration_name,
                    checksum,
                    execution_time_ms
                )
                VALUES (
                    :version,
                    :name,
                    :checksum,
                    :execution_time
                )
            """),
            {
                "version": migration["version"],
                "name": migration["name"],
                "checksum": migration["checksum"],
                "execution_time": execution_time,
            },
        )

    return {
        "version": migration["version"],
        "status": "APPLIED",
        "execution_time_ms": execution_time,
    }


def run_migrations():
    """Initialize tracking and apply pending migrations."""

    tracking_result = initialize_migration_tracking()

    migrations = discover_migrations()

    results = []

    for migration in migrations:

        result = apply_migration(migration)

        results.append(result)

    return {
        "status": "SUCCESS",
        "tracking": tracking_result,
        "total_migrations": len(migrations),
        "results": results,
    }


if __name__ == "__main__":

    result = run_migrations()

    print(result)
