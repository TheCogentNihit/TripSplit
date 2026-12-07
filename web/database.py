"""Use local SQLite or a shared PostgreSQL database behind the same app queries."""

import sqlite3

import psycopg


class PostgresConnection(psycopg.Connection):
    def execute(self, query, params=None):
        # Queries are application constants. Values still go through driver binding.
        return super().execute(query.replace("?", "%s"), params)

    def executemany(self, query, params):
        with self.cursor() as cursor:
            cursor.executemany(query.replace("?", "%s"), params)

    def __exit__(self, exc_type, exc, traceback):
        # Match sqlite3: commit or roll back here, while closing() owns the connection.
        if exc_type is None:
            self.commit()
        else:
            self.rollback()


def connect(directory, database_url):
    if database_url:
        return PostgresConnection.connect(database_url, connect_timeout=5, prepare_threshold=None)
    return sqlite3.connect(directory / "trips.sqlite3", timeout=10)


def begin_write(connection):
    """Keep read, permission check and write atomic across app instances."""
    if isinstance(connection, PostgresConnection):
        connection.execute("SELECT pg_advisory_xact_lock(1414746188)")
    else:
        connection.execute("BEGIN IMMEDIATE")
