"""Password accounts, public demo profiles, and revocable browser sessions."""

import hashlib
import json
import re
import secrets
import time
from contextlib import closing
from typing import NamedTuple

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import domain
from .database import begin_write
from .demo_trips import ITINERARIES, build_demo_trip
from .security import limit_public_action

DEMO_ISSUER = "tripsplit-demo"
LOCAL_ISSUER = "tripsplit-local"
DEMO_PROFILES = (
    ("demo-aman", "AmanTrip26!", "Aman"),
    ("demo-riya", "RiyaTrip26!", "Riya"),
)
DEMO_HASHES = {username: generate_password_hash(password) for username, password, _ in DEMO_PROFILES}
SESSION_LIFETIME = 14 * 24 * 60 * 60
USERNAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{2,31}")


class Account(NamedTuple):
    id: str
    name: str
    issuer: str

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    name TEXT NOT NULL,
    UNIQUE(issuer, subject)
);
CREATE TABLE IF NOT EXISTS account_passwords (
    account TEXT PRIMARY KEY REFERENCES accounts(id),
    password_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_sessions (
    digest TEXT PRIMARY KEY,
    account TEXT NOT NULL,
    expires BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS demo_workspaces (
    name TEXT PRIMARY KEY,
    trip TEXT NOT NULL
);
"""


def session_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def signed_in_account(connect, token):
    with closing(connect()) as con:
        row = con.execute(
            """SELECT accounts.id, name, issuer FROM accounts JOIN account_sessions
               ON accounts.id=account_sessions.account
               WHERE digest=? AND expires>? AND issuer IN (?,?)""",
            (session_digest(token), int(time.time()), DEMO_ISSUER, LOCAL_ISSUER),
        ).fetchone()
    return Account(*row) if row else None


def demo_workspace(connection):
    return connection.execute(
        "SELECT trip FROM demo_workspaces WHERE name=?", ("rajasthan",)
    ).fetchone()


def demo_account(connection, username):
    account = connection.execute(
        "SELECT id, name, issuer FROM accounts WHERE issuer=? AND subject=?", (DEMO_ISSUER, username)
    ).fetchone()
    return Account(*account)


def account_workspace(connection, account):
    if account.issuer == DEMO_ISSUER:
        return demo_workspace(connection)[0]
    trips = (
        json.loads(row[0]) for row in connection.execute(
            'SELECT data FROM trips JOIN access ON trip=id WHERE "user"=?', (account.id,)
        )
    )
    current = max(trips, key=lambda trip: (not trip["closed"], trip["created_at"]), default=None)
    return current["id"] if current else None


def ensure_demo_workspaces(connection):
    """Seed missing fixtures while the caller holds the database write lock."""
    existing = dict(connection.execute("SELECT name, trip FROM demo_workspaces"))
    missing = [key for key in ("rajasthan", *ITINERARIES) if key not in existing]
    if not missing:
        return existing["rajasthan"]

    accounts = {}
    for username, _, name in DEMO_PROFILES:
        connection.execute(
            """INSERT INTO accounts VALUES(?,?,?,?)
               ON CONFLICT(issuer,subject) DO NOTHING""",
            (domain.uid(), DEMO_ISSUER, username, name),
        )
        accounts[name], = connection.execute(
            "SELECT id FROM accounts WHERE issuer=? AND subject=?", (DEMO_ISSUER, username)
        ).fetchone()

    for key in missing:
        trip = domain.demo() if key == "rajasthan" else build_demo_trip(ITINERARIES[key])
        trip.update(demo=True, created_at=time.time_ns(), invite_expires=int(time.time()) + 7 * 24 * 60 * 60)
        connection.execute(
            "INSERT INTO trips VALUES(?,?,?)", (trip["id"], trip["invite"], json.dumps(trip))
        )
        for member in trip["members"]:
            if member["name"] in accounts:
                connection.execute(
                    "INSERT INTO access VALUES(?,?,?)",
                    (accounts[member["name"]], trip["id"], member["id"]),
                )
        connection.execute("INSERT INTO demo_workspaces VALUES(?,?)", (key, trip["id"]))
        existing[key] = trip["id"]
    return existing["rajasthan"]


def replace_session(connection, account):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    connection.execute("DELETE FROM account_sessions WHERE expires<=?", (now,))
    revoke_session(connection)
    connection.execute(
        "INSERT INTO account_sessions VALUES(?,?,?)",
        (session_digest(token), account, now + SESSION_LIFETIME),
    )
    return token


def revoke_session(connection):
    token = session.get("account_token")
    if token:
        connection.execute("DELETE FROM account_sessions WHERE digest=?", (session_digest(token),))


def reset_browser_session():
    guest = session.get("user")
    session.clear()
    if guest:
        session["user"] = guest


def start_browser_session(token):
    reset_browser_session()
    session["account_token"] = token
    session.permanent = True


def register_accounts(app, connect, tabs):
    auth = Blueprint("auth", __name__, url_prefix="/auth")

    def form_context():
        next_path = request.values.get("next", "")
        if next_path not in {"/trips", "/trips#create", "/join"} and not re.fullmatch(rf"/join/{domain.INVITE_PATTERN}", next_path):
            next_path = ""
        section = request.values.get("section")
        return next_path, section if section in tabs else ""

    def destination(account, next_path, section):
        if next_path:
            return next_path
        demo = account.issuer == DEMO_ISSUER
        section = section or ("Discover" if demo else "Overview")
        if demo or section != "Overview":
            with closing(connect()) as con:
                trip_id = account_workspace(con, account)
            if trip_id:
                return url_for("workspace", tid=trip_id, tab=section)
        return url_for("library")

    def auth_form(next_path, section, *, error="", status=200, registration=False, values=None):
        return render_template(
            "home.html", show_login=True, show_register=registration, profiles=DEMO_PROFILES,
            login_error=error, login_section=section, next_path=next_path, featured_trip=None,
            auth_values=values or {},
        ), status

    @auth.route("/login", methods=["GET", "POST"])
    def login():
        next_path, section = form_context()
        if request.method == "GET":
            if g.account:
                return redirect(destination(g.account, next_path, section))
            return auth_form(next_path, section)

        limit_public_action(connect, app.secret_key, request.remote_addr, "login", 30, 500)
        username = request.form.get("username", "").strip().lower()[:80]
        password = request.form.get("password", "")
        demo = username in DEMO_HASHES
        with closing(connect()) as con:
            local = con.execute(
                """SELECT accounts.id, name, password_hash FROM accounts JOIN account_passwords
                   ON accounts.id=account_passwords.account WHERE issuer=? AND subject=?""",
                (LOCAL_ISSUER, username),
            ).fetchone()
        stored_hash = DEMO_HASHES.get(username)
        if not stored_hash:
            stored_hash = local[2] if local else DEMO_HASHES[DEMO_PROFILES[0][0]]
        verified = check_password_hash(stored_hash, password[:128])
        if not verified or len(password) > 128 or not (demo or local):
            return auth_form(next_path, section, error="The username or password is incorrect.",
                             status=401, values={"username": username})

        with closing(connect()) as con, con:
            begin_write(con)
            if demo:
                ensure_demo_workspaces(con)
                account = demo_account(con, username)
            else:
                account = Account(local[0], local[1], LOCAL_ISSUER)
            token = replace_session(con, account.id)
        start_browser_session(token)
        return redirect(destination(account, next_path, section))

    @auth.route("/register", methods=["GET", "POST"])
    def register():
        next_path, section = form_context()
        if g.account and request.method == "GET":
            return redirect(destination(g.account, next_path, section))
        if request.method == "GET":
            return auth_form(next_path, section, registration=True)

        limit_public_action(connect, app.secret_key, request.remote_addr, "register", 40, 800)
        username = request.form.get("username", "").strip().lower()
        name = request.form.get("display", "").strip()
        password = request.form.get("password", "")
        values = {"username": username[:32], "display": name[:60]}

        def invalid(error, status=400):
            return auth_form(next_path, section, error=error, status=status, registration=True, values=values)

        if not 1 <= len(name) <= 60:
            return invalid("Enter a display name with up to 60 characters.")
        if not USERNAME_PATTERN.fullmatch(username):
            return invalid("Use 3–32 letters, numbers, hyphens, or underscores for your username.")
        if username.startswith("demo-"):
            return invalid("Choose a username without the reserved demo- prefix.")
        if not 12 <= len(password) <= 128:
            return invalid("Choose a password with 12–128 characters.")
        if password != request.form.get("confirm"):
            return invalid("The two passwords must match.")

        account = Account(domain.uid(), name, LOCAL_ISSUER)
        password_hash = generate_password_hash(password)
        with closing(connect()) as con, con:
            begin_write(con)
            created = con.execute(
                """INSERT INTO accounts VALUES(?,?,?,?)
                   ON CONFLICT(issuer,subject) DO NOTHING RETURNING id""",
                (account.id, account.issuer, username, account.name),
            ).fetchone()
            if not created:
                return invalid("That username is already in use.", 409)
            con.execute("INSERT INTO account_passwords VALUES(?,?)", (account.id, password_hash))
            token = replace_session(con, account.id)
        start_browser_session(token)
        return redirect(next_path or url_for("library", _anchor="create"))

    @auth.post("/logout")
    def logout():
        next_path, _ = form_context()
        with closing(connect()) as con, con:
            revoke_session(con)
        reset_browser_session()
        session["skip_demo_entry"] = True
        session.permanent = True
        if request.form.get("switch"):
            return redirect(url_for("auth.login", next=next_path) if next_path else url_for("auth.login"))
        flash("You’re signed out.", "signed-out")
        return redirect(url_for("home"))

    app.register_blueprint(auth)
