import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, timedelta
from threading import Barrier

import pytest
from werkzeug.security import generate_password_hash

from backend.library import create_app


REGISTRATION = {
    "username": "guest-reader",
    "display_name": "Guest Reader",
    "phone": "+880 (17) 1234-5678",
    "address": "18 Sample Street, Dhaka",
    "password": "test-reader-password",
}
ADMIN_PASSWORD = "test-account-manager"
CONTACT_FIELDS = {"phone", "address", "password", "password_hash"}


@pytest.fixture
def app(tmp_path):
    return create_app({"TESTING": True, "DATABASE": str(tmp_path / "library.sqlite3")})


def _headers(client):
    return {"X-CSRF-Token": client.get("/api/session").get_json()["csrf_token"]}


def _register(client, **changes):
    return client.post("/api/auth/register", json={**REGISTRATION, **changes}, headers=_headers(client))


def _sign_in(client, username, password):
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers=_headers(client))


@pytest.fixture
def admin(app):
    account = app.test_cli_runner().invoke(
        args=["create-user", "--username", "admin", "--display-name", "Administrator", "--role", "admin"],
        input=f"{ADMIN_PASSWORD}\n{ADMIN_PASSWORD}\n",
    )
    assert account.exit_code == 0, account.output
    client = app.test_client()
    assert _sign_in(client, "admin", ADMIN_PASSWORD).status_code == 200
    return client


@pytest.fixture
def book_id(admin):
    result = admin.post(
        "/api/books",
        json={"title": "A Book to Borrow", "author": "A. Writer", "published_year": 2003, "total_copies": 1},
        headers=_headers(admin),
    )
    assert result.status_code == 201
    return result.get_json()["id"]


def test_guest_registers_as_active_member_and_can_sign_in_again(app):
    client = app.test_client()
    assert client.post("/api/auth/register", json=REGISTRATION).status_code == 403

    joined = _register(client, role="admin", is_active=False)
    assert joined.status_code == 201
    data = joined.get_json()
    assert set(data) == {"user", "csrf_token", "loan"}
    assert data["loan"] is None
    profile = data["user"]
    assert profile == {
        "id": profile["id"], "username": REGISTRATION["username"], "display_name": REGISTRATION["display_name"],
        "role": "member", "is_active": True,
    }
    assert client.get("/api/session").get_json()["user"] == profile
    assert _register(client, username="second-account").status_code == 409

    returning = app.test_client()
    result = _sign_in(returning, " GUEST-READER ", REGISTRATION["password"])
    assert result.status_code == 200
    assert result.get_json()["user"] == profile


@pytest.mark.parametrize(
    "changes", [
        {"phone": "++1 800 555 1212"}, {"phone": "123456"}, {"phone": "1234567890123456"},
        {"phone": 1712345678}, {"phone": "+1 800 LOGIN"}, {"address": "\n  "}, {"address": "a" * 301},
        {"address": None}, {"display_name": ""}, {"username": "wrong name"}, {"password": "short"},
    ],
)
def test_registration_rejects_invalid_fields(app, changes):
    client = app.test_client()
    result = _register(client, **changes)
    assert result.status_code == 400
    assert isinstance(result.get_json()["error"], str)
    assert client.get("/api/session").get_json()["user"] is None


def test_username_is_unique_and_a_guest_cannot_replace_existing_contact(app, admin):
    original = _register(app.test_client()).get_json()["user"]
    duplicate = _register(app.test_client(), username=" GUEST-READER ", phone="555-0101")
    assert duplicate.status_code == 409
    profile = admin.get(f"/api/users/{original['id']}").get_json()
    assert profile["phone"] == REGISTRATION["phone"]


def test_member_contacts_restricted_to_admin_and_preserved_on_update(app, admin):
    reader = app.test_client()
    profile = _register(reader, phone=f"  {REGISTRATION['phone']}  ").get_json()["user"]
    path = f"/api/users/{profile['id']}"
    assert app.test_client().get(path).status_code == 401
    assert reader.get(path).status_code == 403

    details = admin.get(path).get_json()
    assert details == {**profile, "phone": REGISTRATION["phone"], "address": REGISTRATION["address"]}
    assert details in admin.get("/api/users").get_json()
    assert admin.get("/api/members").get_json() == [profile]

    librarian_password = "test-librarian-password"
    new_staff = admin.post(
        "/api/users",
        json={"username": "librarian", "display_name": "Librarian", "role": "librarian", "password": librarian_password},
        headers=_headers(admin),
    )
    assert new_staff.status_code == 201
    librarian = app.test_client()
    assert _sign_in(librarian, "librarian", librarian_password).status_code == 200
    assert librarian.get("/api/members").get_json() == [profile]
    assert librarian.get(path).status_code == 403

    edit = {**profile, "display_name": "Reader Corrected", "address": "New address"}
    updated = admin.put(path, json=edit, headers=_headers(admin))
    assert updated.status_code == 200
    assert updated.get_json()["phone"] == REGISTRATION["phone"]
    assert updated.get_json()["address"] == "New address"
    assert not (CONTACT_FIELDS & reader.get("/api/session").get_json()["user"].keys())


def test_registration_and_loan_commit_together(app, book_id):
    guest = app.test_client()
    response = _register(guest, book_id=book_id)
    assert response.status_code == 201
    result = response.get_json()
    loan = result["loan"]
    assert loan["book_id"] == book_id
    assert loan["member_id"] == result["user"]["id"]
    assert loan["due_date"] == (date.today() + timedelta(days=14)).isoformat()
    assert not (CONTACT_FIELDS & loan.keys())
    assert guest.get("/api/loans").get_json() == [loan]
    anonymous_book = app.test_client().get(f"/api/books/{book_id}").get_json()
    assert anonymous_book["available_copies"] == 0
    assert not (CONTACT_FIELDS & anonymous_book.keys())


def test_failed_checkout_rolls_back_the_new_account(app, admin, book_id):
    active = _register(app.test_client(), username="already-borrowing", book_id=book_id)
    assert active.status_code == 201

    for selected_book, status in ((True, 400), (book_id + 100, 404), (book_id, 409)):
        guest = app.test_client()
        failed = _register(guest, book_id=selected_book)
        assert failed.status_code == status
        assert guest.get("/api/session").get_json()["user"] is None

    assert REGISTRATION["username"] not in {user["username"] for user in admin.get("/api/users").get_json()}
    assert _register(app.test_client()).status_code == 201


def test_concurrent_guests_create_only_one_account_for_the_last_copy(app, admin, book_id):
    ready = Barrier(2)

    def checkout(username):
        client = app.test_client()
        headers = _headers(client)
        ready.wait(timeout=10)
        return client.post(
            "/api/auth/register", json={**REGISTRATION, "username": username, "book_id": book_id}, headers=headers,
        )

    usernames = ["first-guest", "second-guest"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(checkout, usernames))

    assert sorted(response.status_code for response in results) == [201, 409]
    successful = next(response.get_json()["user"]["username"] for response in results if response.status_code == 201)
    accounts = {user["username"] for user in admin.get("/api/users").get_json()}
    assert accounts.intersection(usernames) == {successful}
    assert len(admin.get("/api/loans").get_json()) == 1


def test_database_upgrade_retains_existing_accounts(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            """
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE, display_name TEXT NOT NULL,
                role TEXT NOT NULL, is_active INTEGER NOT NULL DEFAULT 1, password_hash TEXT NOT NULL,
                session_version INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        connection.execute(
            "INSERT INTO users (username, display_name, role, password_hash) VALUES (?, ?, ?, ?)",
            ("legacy", "Legacy User", "admin", generate_password_hash(ADMIN_PASSWORD, method="scrypt")),
        )

    app = create_app({"TESTING": True, "DATABASE": str(path)})
    legacy = app.test_client()
    assert _sign_in(legacy, "legacy", ADMIN_PASSWORD).status_code == 200
    assert legacy.get("/api/users/1").get_json() == {
        "id": 1, "username": "legacy", "display_name": "Legacy User", "role": "admin", "is_active": True,
    }
    assert _register(app.test_client()).status_code == 201
