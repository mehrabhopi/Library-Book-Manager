import re
import secrets
from functools import wraps
from hashlib import sha256
from time import time

import click
from flask import Blueprint, abort, current_app, g, jsonify, request, session
from flask.cli import with_appcontext
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db, write_transaction


auth = Blueprint("auth", __name__)
ROLES = ("admin", "librarian", "member")
USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}", re.IGNORECASE | re.ASCII)
USER_ID = re.compile(r"[0-9]{1,19}")
PHONE_NUMBER = re.compile(r"\+?[\d(). \u00a0-]{1,40}")
READ_METHODS = {"GET", "HEAD", "OPTIONS"}
UNKNOWN_PASSWORD_HASH = generate_password_hash(secrets.token_urlsafe(32), method="scrypt")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'librarian', 'member')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    password_hash TEXT NOT NULL,
    session_version INTEGER NOT NULL DEFAULT 0,
    phone TEXT,
    address TEXT
);
CREATE TABLE IF NOT EXISTS auth_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_sessions (
    token_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
"""


def init_auth():
    connection = get_db()
    connection.executescript(SCHEMA)
    with write_transaction() as connection:
        columns = {column["name"] for column in connection.execute("PRAGMA table_info(users)")}
        for name in ("phone", "address"):
            if name not in columns:
                connection.execute(f"ALTER TABLE users ADD COLUMN {name} TEXT")
    if current_app.secret_key is not None and not isinstance(current_app.secret_key, (str, bytes)):
        raise ValueError("LIBRARY_SECRET_KEY must be a string.")
    if not current_app.secret_key:
        with connection:
            connection.execute(
                "INSERT INTO auth_settings (key, value) VALUES ('session_secret', ?) "
                "ON CONFLICT(key) DO NOTHING",
                (secrets.token_urlsafe(48),),
            )
            secret = connection.execute(
                "SELECT value FROM auth_settings WHERE key = 'session_secret'"
            ).fetchone()
        current_app.secret_key = secret["value"]


def _public_user(row):
    return {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "is_active": bool(row["is_active"]),
    }


def _admin_user(row):
    profile = _public_user(row)
    for field in ("phone", "address"):
        if row[field] is not None:
            profile[field] = row[field]
    return profile


def _parse_user_id(value):
    if not USER_ID.fullmatch(value) or not 1 <= int(value) <= 2**63 - 1:
        abort(404, description="Account not found.")
    return int(value)


def _user_row(connection, user_id):
    return connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def _token_hash(token):
    return sha256(token.encode("ascii")).hexdigest()


def current_user():
    if "signed_in_user" not in g:
        g.signed_in_user = None
        token = session.get("auth_token")
        if token:
            user = get_db().execute(
                """
                SELECT users.id, users.username, users.display_name, users.role, users.is_active, users.session_version
                FROM auth_sessions
                JOIN users ON users.id = auth_sessions.user_id
                WHERE token_hash = ? AND expires_at > ? AND users.is_active = 1
                """,
                (_token_hash(token), int(time())),
            ).fetchone()
            if user and user["session_version"] == session.get("session_version"):
                g.signed_in_user = _public_user(user)
    return g.signed_in_user


def _authorized_user(roles):
    user = current_user()
    if user is None:
        abort(401, description="Sign in to continue.")
    if user["role"] not in roles:
        abort(403, description="You do not have permission to do that.")
    return user


def require_roles(*roles):
    def decorate(view):
        @wraps(view)
        def protected_view(*args, **kwargs):
            _authorized_user(roles)
            return view(*args, **kwargs)

        return protected_view

    return decorate


def _api_request():
    return request.path.startswith("/api/")


def protect_csrf():
    if not _api_request() or request.method in READ_METHODS:
        return
    expected = session.get("csrf_token")
    supplied = request.headers.get("X-CSRF-Token", "")
    if not expected or not supplied.isascii() or not secrets.compare_digest(expected, supplied):
        abort(403, description="Your security token expired. Refresh the page and try again.")


def prevent_api_caching(response):
    if _api_request():
        response.headers["Cache-Control"] = "no-store"
    return response


def _session_response(**details):
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return jsonify(user=current_user(), csrf_token=session["csrf_token"], **details)


def _replace_session(user=None, **details):
    previous_token = session.get("auth_token")
    token = secrets.token_urlsafe(32) if user is not None else None
    if previous_token or token:
        connection = get_db()
        with connection:
            if previous_token:
                connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(previous_token),))
            if token:
                now = int(time())
                expires_at = now + int(current_app.permanent_session_lifetime.total_seconds())
                connection.execute("DELETE FROM auth_sessions WHERE expires_at <= ?", (now,))
                connection.execute(
                    "INSERT INTO auth_sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                    (_token_hash(token), user["id"], expires_at),
                )

    session.clear()
    g.pop("signed_in_user", None)
    if token:
        session.permanent = True
        session["auth_token"] = token
        session["session_version"] = user["session_version"]
    return _session_response(**details)


def _json_body():
    try:
        payload = request.get_json(silent=True)
    except RecursionError:
        payload = None
    if not isinstance(payload, dict):
        abort(400, description="Send a valid JSON object.")
    return payload


def _username(value):
    if not isinstance(value, str) or not USERNAME.fullmatch(value.strip()):
        raise ValueError(
            "Username must be 3–32 letters, digits, periods, underscores or hyphens, "
            "and start with a letter or digit."
        )
    return value.strip().lower()


def _text(value, label, minimum, maximum):
    if not isinstance(value, str) or not minimum <= len(value) <= maximum or "\x00" in value:
        raise ValueError(f"{label} must be {minimum}–{maximum} characters.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(f"{label} contains invalid characters.") from None
    return value


def _account_fields(payload, *, new_account):
    username = _username(payload.get("username"))
    display_name = payload.get("display_name")
    if isinstance(display_name, str):
        display_name = display_name.strip()
    display_name = _text(display_name, "Display name", 1, 100)
    role = payload.get("role")
    if role not in ROLES:
        raise ValueError("Role must be admin, librarian or member.")
    active = payload.get("is_active", True if new_account else None)
    if not isinstance(active, bool):
        raise ValueError("Active status must be true or false.")
    return username, display_name, role, active


def _phone(value):
    if (
        not isinstance(value, str)
        or not PHONE_NUMBER.fullmatch(value)
        or not 7 <= sum(character.isdecimal() for character in value) <= 15
    ):
        raise ValueError("Enter a phone number with 7–15 digits and an optional leading plus sign.")
    return value


def _address(value):
    return _text(value, "Address", 1, 300)


def _contact_fields(payload, *, required=False):
    contact = {}
    for field, validate in (("phone", _phone), ("address", _address)):
        if not required and field not in payload:
            continue
        value = payload.get(field)
        if isinstance(value, str):
            value = value.strip()
        contact[field] = None if not required and value in (None, "") else validate(value)
    return contact


def _new_password(value):
    return _text(value, "Password", 10, 128)


def _password_matches(password_hash, value):
    try:
        password = _text(value, "Password", 1, 128)
    except ValueError:
        return False
    return check_password_hash(password_hash, password)


def _insert_user(connection, fields, password_hash, *, phone=None, address=None):
    inserted = connection.execute(
        """
        INSERT INTO users (username, display_name, role, is_active, password_hash, phone, address)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(username) DO NOTHING
        """,
        (*fields, password_hash, phone, address),
    )
    if inserted.rowcount == 0:
        return None
    return _user_row(connection, inserted.lastrowid)


def _begin_admin_write(connection):
    connection.execute("BEGIN IMMEDIATE")
    g.pop("signed_in_user", None)
    return _authorized_user(("admin",))


@auth.get("/session")
def get_session():
    return _session_response()


@auth.post("/auth/register")
def register():
    if current_user() is not None:
        abort(409, description="You are already signed in to a library account.")

    payload = _json_body()
    try:
        fields = _account_fields({**payload, "role": "member", "is_active": True}, new_account=True)
        contact = _contact_fields(payload, required=True)
        password = _new_password(payload.get("password"))
    except ValueError as error:
        abort(400, description=str(error))

    password_hash = generate_password_hash(password, method="scrypt")
    loan = None
    with write_transaction() as connection:
        user = _insert_user(connection, fields, password_hash, **contact)
        if user is None:
            abort(409, description="That username is already in use.")
        if "book_id" in payload:
            from .circulation import checkout_registered_member

            loan = checkout_registered_member(connection, payload["book_id"], user["id"])

    return _replace_session(user, loan=loan), 201


@auth.post("/auth/login")
def login():
    payload = _json_body()
    try:
        username = _username(payload.get("username"))
    except ValueError:
        username = ""
    user = get_db().execute(
        "SELECT id, password_hash, is_active, session_version FROM users WHERE username = ?", (username,)
    ).fetchone()
    password_hash = user["password_hash"] if user else UNKNOWN_PASSWORD_HASH
    matches = _password_matches(password_hash, payload.get("password"))
    if not matches or user is None or not user["is_active"]:
        abort(401, description="Incorrect username or password.")
    return _replace_session(user)


@auth.post("/auth/logout")
def logout():
    return _replace_session()


@auth.post("/auth/password")
@require_roles(*ROLES)
def change_password():
    payload = _json_body()
    try:
        password = _new_password(payload.get("new_password"))
    except ValueError as error:
        abort(400, description=str(error))

    connection = get_db()
    user_id = current_user()["id"]
    user = _user_row(connection, user_id)
    if not _password_matches(user["password_hash"], payload.get("current_password")):
        abort(400, description="Current password is incorrect.")

    password_hash = generate_password_hash(password, method="scrypt")
    with connection:
        updated = connection.execute(
            """
            UPDATE users SET password_hash = ?, session_version = session_version + 1
            WHERE id = ? AND is_active = 1 AND session_version = ?
            """,
            (password_hash, user_id, session["session_version"]),
        )
        if updated.rowcount == 0:
            abort(409, description="This account changed. Sign in again and retry.")
        user = _user_row(connection, user_id)
    return _replace_session(user)


@auth.get("/members")
@require_roles("admin", "librarian")
def list_members():
    users = get_db().execute(
        """
        SELECT id, username, display_name, role, is_active FROM users
        WHERE role = 'member' AND is_active = 1
        ORDER BY casefold(display_name), username
        """
    )
    return jsonify([_public_user(user) for user in users])


@auth.get("/users")
@require_roles("admin")
def list_users():
    users = get_db().execute(
        "SELECT id, username, display_name, role, is_active, phone, address FROM users ORDER BY username"
    )
    return jsonify([_admin_user(user) for user in users])


@auth.get("/users/<user_id>")
@require_roles("admin")
def get_user(user_id):
    user_id = _parse_user_id(user_id)
    user = _user_row(get_db(), user_id)
    if user is None:
        abort(404, description="Account not found.")
    return jsonify(_admin_user(user))


@auth.post("/users")
@require_roles("admin")
def create_user():
    payload = _json_body()
    try:
        fields = _account_fields(payload, new_account=True)
        contact = _contact_fields(payload)
        password = _new_password(payload.get("password"))
    except ValueError as error:
        abort(400, description=str(error))

    password_hash = generate_password_hash(password, method="scrypt")
    connection = get_db()
    with connection:
        _begin_admin_write(connection)
        user = _insert_user(connection, fields, password_hash, **contact)
        if user is None:
            abort(409, description="That username is already in use.")
    return jsonify(_admin_user(user)), 201


@auth.put("/users/<user_id>")
@require_roles("admin")
def update_user(user_id):
    user_id = _parse_user_id(user_id)
    payload = _json_body()
    try:
        fields = _account_fields(payload, new_account=False)
        contact = _contact_fields(payload)
        password = _new_password(payload["password"]) if "password" in payload else None
    except ValueError as error:
        abort(400, description=str(error))

    password_hash = generate_password_hash(password, method="scrypt") if password is not None else None
    username, _display_name, role, active = fields
    connection = get_db()
    with connection:
        actor = _begin_admin_write(connection)
        previous = _user_row(connection, user_id)
        if previous is None:
            abort(404, description="Account not found.")

        removing_admin = (
            previous["role"] == "admin" and previous["is_active"] and (role != "admin" or not active)
        )
        if removing_admin:
            other_admin = connection.execute(
                "SELECT 1 FROM users WHERE role = 'admin' AND is_active = 1 AND id != ?",
                (user_id,),
            ).fetchone()
            if other_admin is None:
                abort(409, description="The library must keep at least one active administrator.")
            if actor["id"] == user_id:
                abort(409, description="You cannot change your own role or deactivate your own account.")

        duplicate = connection.execute(
            "SELECT 1 FROM users WHERE username = ? AND id != ?", (username, user_id)
        ).fetchone()
        if duplicate is not None:
            abort(409, description="That username is already in use.")

        invalidate = (
            password_hash is not None or previous["role"] != role or bool(previous["is_active"]) != active
        )
        connection.execute(
            """
            UPDATE users SET username = ?, display_name = ?, role = ?, is_active = ?,
                password_hash = COALESCE(?, password_hash), session_version = session_version + ?,
                phone = ?, address = ?
            WHERE id = ?
            """,
            (
                *fields, password_hash, invalidate,
                contact.get("phone", previous["phone"]), contact.get("address", previous["address"]), user_id,
            ),
        )
        updated = _user_row(connection, user_id)

    if actor["id"] == user_id and invalidate:
        session["session_version"] = updated["session_version"]
    return jsonify(_admin_user(updated))


@click.command("create-user")
@click.option("--username", required=True, help="Account username.")
@click.option("--display-name", required=True, help="Name displayed in the app.")
@click.option("--role", type=click.Choice(ROLES), required=True)
@with_appcontext
def create_user_command(username, display_name, role):
    """Create an active library account."""
    try:
        fields = _account_fields(
            {"username": username, "display_name": display_name, "role": role}, new_account=True
        )
        password = _new_password(click.prompt("Password", hide_input=True, confirmation_prompt=True))
    except ValueError as error:
        raise click.ClickException(str(error)) from None

    password_hash = generate_password_hash(password, method="scrypt")
    connection = get_db()
    with connection:
        user = _insert_user(connection, fields, password_hash)
        if user is None:
            raise click.ClickException("That username is already in use.")
    click.echo(f"Created {user['role']} account '{user['username']}'.")
