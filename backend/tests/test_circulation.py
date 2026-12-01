import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier

import pytest

from backend.library import create_app
from backend.library.db import get_db


BOOK = {
    "title": "The Dispossessed",
    "author": "Ursula K. Le Guin",
    "category": "Fiction",
    "published_year": 1974,
}
ADMIN_PASSWORD = "example-admin-password"
MEMBER_PASSWORD = "example-member-password"


def _create_admin(app):
    result = app.test_cli_runner().invoke(
        args=["create-user", "--username", "admin", "--display-name", "Administrator", "--role", "admin"],
        input=f"{ADMIN_PASSWORD}\n{ADMIN_PASSWORD}\n",
    )
    assert result.exit_code == 0, result.output


def _sign_in(app, username="admin", password=ADMIN_PASSWORD):
    client = app.test_client()
    token = client.get("/api/session").get_json()["csrf_token"]
    result = client.post(
        "/api/auth/login",
        json={"username": username, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert result.status_code == 200, result.get_json()
    return client, {"X-CSRF-Token": result.get_json()["csrf_token"]}


def _create_book(client, headers, copies=1):
    result = client.post("/api/books", json={**BOOK, "total_copies": copies}, headers=headers)
    assert result.status_code == 201, result.get_json()
    return result.get_json()["id"]


def _checkout(client, headers, book_id, member, **fields):
    return client.post(
        "/api/loans", json={"book_id": book_id, "member_id": member["id"], **fields}, headers=headers
    )


@pytest.fixture
def app(tmp_path):
    application = create_app({"TESTING": True, "DATABASE": str(tmp_path / "library.sqlite3")})
    _create_admin(application)
    return application


@pytest.fixture
def staff(app):
    return _sign_in(app)


@pytest.fixture
def members(staff):
    client, headers = staff
    accounts = []
    for name in ("Morgan", "Taylor", "Robin"):
        result = client.post(
            "/api/users",
            json={"username": name.lower(), "display_name": name, "role": "member", "password": MEMBER_PASSWORD},
            headers=headers,
        )
        assert result.status_code == 201, result.get_json()
        accounts.append(result.get_json())
    return accounts


def test_multi_copy_checkout_blocks_duplicates_capacity_and_inventory_reduction(staff, members):
    client, headers = staff
    book_id = _create_book(client, headers, copies=2)
    book_url = f"/api/books/{book_id}"

    first = _checkout(client, headers, book_id, members[0])
    assert first.status_code == 201
    assert first.get_json()["due_date"] == (date.today() + timedelta(days=14)).isoformat()
    assert _checkout(client, headers, book_id, members[0]).status_code == 409
    today = date.today().isoformat()
    second = _checkout(client, headers, book_id, members[1], due_date=today)
    assert second.status_code == 201
    assert second.get_json()["due_date"] == today
    assert _checkout(client, headers, book_id, members[2]).status_code == 409

    book = client.get(book_url).get_json()
    assert (book["total_copies"], book["loan_count"], book["available_copies"]) == (2, 2, 0)
    assert client.put(book_url, json={**BOOK, "total_copies": 1}, headers=headers).status_code == 409
    edited = client.put(book_url, json=BOOK, headers=headers)
    assert edited.status_code == 200 and edited.get_json()["total_copies"] == 2
    assert client.delete(book_url, headers=headers).status_code == 409
    ambiguous_return = client.post(f"{book_url}/return", headers=headers)
    assert ambiguous_return.status_code == 409 and "specific loan" in ambiguous_return.get_json()["error"]

    return_path = f"/api/loans/{first.get_json()['id']}/return"
    returned = client.post(return_path, headers=headers)
    assert returned.status_code == 200
    assert returned.get_json()["status"] == "returned" and returned.get_json()["returned_at"].endswith("Z")
    assert client.post(return_path, headers=headers).status_code == 409
    assert client.get(book_url).get_json()["available_copies"] == 1


def test_fifo_holds_and_history_survive_catalog_deletion(app, staff, members):
    client, headers = staff
    first_member, second_member, last_member = members
    second_client, second_headers = _sign_in(app, second_member["username"], MEMBER_PASSWORD)
    last_client, last_headers = _sign_in(app, last_member["username"], MEMBER_PASSWORD)
    book_id = _create_book(client, headers)
    book_url = f"/api/books/{book_id}"
    initial_loan = _checkout(client, headers, book_id, first_member).get_json()

    guest = app.test_client()
    assert guest.get("/api/loans").status_code == 401
    assert client.get(book_url).get_json()["borrower_name"] == first_member["display_name"]
    assert "borrower_name" not in guest.get(book_url).get_json()
    assert "borrower_name" not in second_client.get(book_url).get_json()
    assert second_client.get("/api/loans").get_json() == []

    hold_identities = {"book_id": book_id}
    second = second_client.post("/api/holds", json=hold_identities, headers=second_headers)
    last = last_client.post("/api/holds", json=hold_identities, headers=last_headers)
    assert second.status_code == last.status_code == 201
    assert (second.get_json()["status"], second.get_json()["position"]) == ("waiting", 1)
    assert (last.get_json()["status"], last.get_json()["position"]) == ("waiting", 2)
    assert second_client.post("/api/holds", json=hold_identities, headers=second_headers).status_code == 409
    assert second_client.get("/api/holds").get_json() == [second.get_json()]
    last_cancel_url = f"/api/holds/{last.get_json()['id']}/cancel"
    assert second_client.post(last_cancel_url, headers=second_headers).status_code == 404

    assert client.post(f"/api/loans/{initial_loan['id']}/return", headers=headers).status_code == 200
    states = [(row["status"], row["position"]) for row in client.get("/api/holds").get_json()]
    assert states == [("ready", 1), ("waiting", 2)]
    assert client.get(book_url).get_json()["available_copies"] == 0
    assert client.delete(book_url, headers=headers).status_code == 409
    assert client.post(f"{book_url}/borrow", json={"borrower_name": "Walk-up"}, headers=headers).status_code == 409
    assert _checkout(client, headers, book_id, last_member).status_code == 409

    claimed = _checkout(client, headers, book_id, second_member)
    assert claimed.status_code == 201
    assert second_client.get("/api/loans").get_json() == [claimed.get_json()]
    assert second_client.post("/api/holds", json=hold_identities, headers=second_headers).status_code == 409
    states = [(row["status"], row["position"]) for row in client.get("/api/holds").get_json()]
    assert states == [("fulfilled", None), ("waiting", 1)]

    assert client.post(f"/api/loans/{claimed.get_json()['id']}/return", headers=headers).status_code == 200
    assert last_client.get("/api/holds").get_json()[0]["status"] == "ready"
    cancelled = last_client.post(last_cancel_url, headers=last_headers)
    assert cancelled.status_code == 200 and cancelled.get_json()["status"] == "cancelled"
    assert client.get(book_url).get_json()["available_copies"] == 1
    assert client.delete(book_url, headers=headers).status_code == 204

    for url in ("/api/loans?status=returned", "/api/holds"):
        history = client.get(url).get_json()
        assert len(history) == 2
        assert all(row["book_id"] is None and row["title"] == BOOK["title"] for row in history)


def test_disabled_member_releases_ready_hold(staff, members):
    client, headers = staff
    member = members[0]
    book_id = _create_book(client, headers)
    hold = client.post("/api/holds", json={"book_id": book_id, "member_id": member["id"]}, headers=headers)
    assert hold.status_code == 201 and hold.get_json()["status"] == "ready"
    assert client.get(f"/api/books/{book_id}").get_json()["available_copies"] == 0

    updated = client.put(f"/api/users/{member['id']}", json={**member, "is_active": False}, headers=headers)
    assert updated.status_code == 200
    assert client.get("/api/holds").get_json()[0]["status"] == "cancelled"
    assert client.get(f"/api/books/{book_id}").get_json()["available_copies"] == 1
    assert _checkout(client, headers, book_id, member).status_code == 409


def test_overdue_filter_uses_due_date_and_rejects_invalid_new_due_dates(app, staff, members):
    client, headers = staff
    book_id = _create_book(client, headers)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    assert _checkout(client, headers, book_id, members[0], due_date=yesterday).status_code == 400
    assert _checkout(client, headers, book_id, members[0], due_date="20991010").status_code == 400
    result = _checkout(client, headers, book_id, members[0])
    assert result.status_code == 201
    loan_id = result.get_json()["id"]
    with app.app_context():
        connection = get_db()
        with connection:
            connection.execute("UPDATE loans SET due_date = ? WHERE id = ?", (yesterday, loan_id))

    assert client.get("/api/loans?status=invalid").status_code == 400
    assert client.get("/api/loans?status=active").get_json() == []
    overdue = client.get("/api/loans?status=overdue").get_json()
    assert [(loan["id"], loan["status"]) for loan in overdue] == [(loan_id, "overdue")]


def test_two_concurrent_checkouts_do_not_oversell_last_copy(app, staff, members):
    client, headers = staff
    second_client, second_headers = _sign_in(app)
    book_id = _create_book(client, headers)
    start = Barrier(2, timeout=5)

    def checkout(local_client, local_headers, member):
        start.wait()
        return _checkout(local_client, local_headers, book_id, member).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        one = executor.submit(checkout, client, headers, members[0])
        two = executor.submit(checkout, second_client, second_headers, members[1])
    assert sorted((one.result(), two.result())) == [201, 409]
    assert len(client.get("/api/loans").get_json()) == 1


def test_self_borrow_uses_session_member_and_default_due_date(app, staff, members):
    client, headers = staff
    book_id = _create_book(client, headers, copies=2)
    checkout_path = f"/api/books/{book_id}/self-borrow"
    borrower, borrower_headers = _sign_in(app, members[0]["username"], MEMBER_PASSWORD)
    other, _ = _sign_in(app, members[1]["username"], MEMBER_PASSWORD)
    guest = app.test_client()
    guest_token = guest.get("/api/session").get_json()["csrf_token"]

    assert guest.post(checkout_path, headers={"X-CSRF-Token": guest_token}).status_code == 401
    assert client.post(checkout_path, headers=headers).status_code == 403
    custom_due = (date.today() + timedelta(days=45)).isoformat()
    result = borrower.post(
        checkout_path, json={"member_id": members[1]["id"], "due_date": custom_due}, headers=borrower_headers
    )
    assert result.status_code == 201
    loan = result.get_json()
    assert loan["member_id"] == members[0]["id"]
    assert loan["due_date"] == (date.today() + timedelta(days=14)).isoformat()
    assert borrower.get("/api/loans").get_json() == [loan]
    assert other.get("/api/loans").get_json() == []
    assert borrower.post(checkout_path, headers=borrower_headers).status_code == 409


def test_self_borrow_respects_reservation_priority_and_physical_capacity(app, staff, members):
    client, headers = staff
    book_id = _create_book(client, headers)
    checkout_path = f"/api/books/{book_id}/self-borrow"
    holder, holder_headers = _sign_in(app, members[0]["username"], MEMBER_PASSWORD)
    visitor, visitor_headers = _sign_in(app, members[1]["username"], MEMBER_PASSWORD)

    hold = holder.post("/api/holds", json={"book_id": book_id}, headers=holder_headers)
    assert hold.status_code == 201 and hold.get_json()["status"] == "ready"
    blocked = visitor.post(checkout_path, headers=visitor_headers)
    assert blocked.status_code == 409 and "reserved" in blocked.get_json()["error"]
    assert holder.post(checkout_path, headers=holder_headers).status_code == 201
    assert holder.get("/api/holds").get_json()[0]["status"] == "fulfilled"
    no_copies = visitor.post(checkout_path, headers=visitor_headers)
    assert no_copies.status_code == 409 and "No copies" in no_copies.get_json()["error"]


def test_self_borrow_rejects_digital_only_and_out_of_range_books(app, staff, members):
    client, _ = staff
    result = app.test_cli_runner().invoke(args=["seed-digital"])
    assert result.exit_code == 0, result.output
    book = client.get("/api/books?search=The Secret Garden").get_json()[0]
    borrower, headers = _sign_in(app, members[0]["username"], MEMBER_PASSWORD)
    unavailable = borrower.post(f"/api/books/{book['id']}/self-borrow", headers=headers)
    assert unavailable.status_code == 409 and "available online" in unavailable.get_json()["error"]
    assert borrower.post(f"/api/books/{2**63}/self-borrow", headers=headers).status_code == 404
    assert borrower.get("/api/loans").get_json() == []


def test_migration_imports_existing_loan_once_and_does_not_resurrect_it(tmp_path):
    database = tmp_path / "previous.sqlite3"
    connection = sqlite3.connect(database)
    with connection:
        connection.execute(
            """
            CREATE TABLE books (
                id INTEGER PRIMARY KEY, title TEXT, author TEXT, category TEXT,
                published_year INTEGER, is_borrowed INTEGER, borrower_name TEXT, created_at TEXT
            )
            """
        )
        connection.execute(
            "INSERT INTO books VALUES (42, 'Older catalog title', 'I. Author', 'History', 1980, 1, 'Maya', '2024-01-01T00:00:00Z')"
        )
    connection.close()

    config = {"TESTING": True, "DATABASE": str(database)}
    original = create_app(config)
    _create_admin(original)
    restarted = create_app(config)
    client, headers = _sign_in(restarted)
    book = client.get("/api/books/42").get_json()
    assert (book["total_copies"], book["loan_count"], book["borrower_name"]) == (1, 1, "Maya")
    imported = client.get("/api/loans").get_json()
    assert len(imported) == 1
    assert imported[0]["member_id"] is None and imported[0]["member_name"] == "Maya"
    assert client.post("/api/books/42/return", headers=headers).status_code == 200

    after_return, _ = _sign_in(create_app(config))
    history = after_return.get("/api/loans").get_json()
    assert len(history) == 1 and history[0]["status"] == "returned"
    assert after_return.get("/api/books/42").get_json()["available_copies"] == 1
