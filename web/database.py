"""Use local SQLite or a shared PostgreSQL database behind the same app queries."""

import sqlite3

import psycopg


class PostgresConnection(psycopg.Connection):
    """Adapt psycopg connections to the sqlite3 query and context-manager interface."""

    def execute(self, query, params=None):
        """Translate sqlite-style '?' placeholders to psycopg '%s' placeholders."""
        # Queries are application constants. Values still go through driver binding.
        return super().execute(query.replace("?", "%s"), params)

    def executemany(self, query, params):
        """Execute a parameterized query across a sequence of parameter tuples."""
        with self.cursor() as cursor:
            cursor.executemany(query.replace("?", "%s"), params)

    def __exit__(self, exc_type, exc, traceback):
        """Commit on clean exit or roll back on error without closing the connection."""
        # Match sqlite3: commit or roll back here, while closing() owns the connection.
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def connect(directory, database_url):
    """Open a PostgreSQL connection when configured, otherwise a local SQLite database."""
    if database_url:
        # Disable server-side prepared statements so transaction poolers (e.g. PgBouncer) never lose plans.
        return PostgresConnection.connect(database_url, connect_timeout=5, prepare_threshold=None)
    return sqlite3.connect(directory / "trips.sqlite3", timeout=10)


def begin_write(connection):
    """Keep read, permission check and write atomic across app instances."""
    if isinstance(connection, PostgresConnection):
        # Serialize read-check-write transactions across workers; released automatically at commit/rollback.
        connection.execute("SELECT pg_advisory_xact_lock(1414746188)")
    else:
        connection.execute("BEGIN IMMEDIATE")
