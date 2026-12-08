"""Shared session signing material and hourly provider quotas."""

import hashlib
import hmac
import os
import secrets
import tempfile
import time
from contextlib import closing

from werkzeug.exceptions import TooManyRequests
from werkzeug.serving import WSGIRequestHandler

from .database import begin_write

RATE_SCHEMA = """
CREATE TABLE IF NOT EXISTS discovery_quota (
    scope TEXT PRIMARY KEY,
    hour INTEGER NOT NULL,
    hits INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS discovery_quota_hour ON discovery_quota(hour);
"""

CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "font-src 'self'",
    "img-src 'self' data: https://tile.openstreetmap.org",
    "connect-src 'self'",
    "manifest-src 'self'",
    "worker-src 'self'",
    "form-action 'self'",
    "base-uri 'none'",
    "frame-ancestors 'none'",
))


def signing_key(directory):
    configured = os.environ.get("TRIPSPLIT_SECRET_KEY", "").encode()
    if configured:
        if len(configured) < 32:
            raise ValueError("TRIPSPLIT_SECRET_KEY must be at least 32 bytes.")
        return configured

    path = directory / "session.key"
    if not path.exists():
        # Publish a complete key atomically so simultaneous server workers share it.
        fd, temporary = tempfile.mkstemp(prefix=".session-", dir=directory)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(secrets.token_bytes(32))
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            os.unlink(temporary)
    key = path.read_bytes()
    if len(key) < 32:
        raise ValueError("The stored session signing key is incomplete.")
    return key


def reserve_quota(connection, limits):
    """Charge all buckets in the same transaction, or leave all untouched."""
    hour = int(time.time()) // 3600
    with connection:
        begin_write(connection)
        for scope, limit in limits.items():
            used = connection.execute(
                "SELECT hits FROM discovery_quota WHERE scope=? AND hour=?", (scope, hour)
            ).fetchone()
            if (used[0] if used else 0) >= limit:
                return False

        connection.execute("DELETE FROM discovery_quota WHERE hour < ?", (hour,))
        connection.executemany(
            """INSERT INTO discovery_quota(scope,hour,hits) VALUES(?,?,1)
               ON CONFLICT(scope) DO UPDATE SET hour=excluded.hour, hits=discovery_quota.hits+1""",
            ((scope, hour) for scope in limits),
        )
        return True


def reserve_discovery(connection, identity, per_user, total, secret=None, address=None, per_peer=None):
    # Keep the existing buckets so restarting does not reset discovery usage.
    limits = {f"user:{identity}": per_user, "all": total}
    if secret is not None and per_peer is not None:
        peer = hmac.new(secret, (address or "unknown").encode(), hashlib.sha256).hexdigest()
        limits[f"discover:peer:{peer}"] = per_peer
    return reserve_quota(connection, limits)


def limit_public_action(connect, secret, address, action, per_peer, total):
    peer = hmac.new(secret, (address or "unknown").encode(), hashlib.sha256).hexdigest()
    with closing(connect()) as con:
        allowed = reserve_quota(con, {
            f"public:{action}:peer:{peer}": per_peer,
            f"public:{action}:all": total,
        })
    if not allowed:
        raise TooManyRequests(
            "This action reached its hourly limit. Please try again later.",
            retry_after=3600 - int(time.time()) % 3600,
        )


class PrivateRequestHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        path = self.path.partition("?")[0]
        normalized = "/" + path.lstrip("/")
        if normalized.startswith("/join/"):
            self.log("info", "%s /join/[redacted] %s", self.command, code)
        elif normalized.startswith("/auth/"):
            self.log("info", "%s %s %s", self.command, normalized, code)
        else:
            super().log_request(code, size)
