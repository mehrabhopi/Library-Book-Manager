from datetime import date, datetime

import pytest
from werkzeug.security import generate_password_hash

from backend.library import create_app
from backend.library.db import get_db


BOOK = {
    "title": "The Left Hand of Darkness",
    "author": "Ursula K. Le Guin",
    "category": "Fiction",
    "published_year": 1969,
}
STAFF_PASSWORD = "catalog-test-password"
STAFF_PASSWORD_HASH = generate_password_hash(STAFF_PASSWORD)


@pytest.fixture
def app(tmp_path):
    return create_app({
        "TESTING": True,
        "DATABASE": str(tmp_path / "library.sqlite3"),
        "SECRET_KEY": "catalog-test-only",
    })


@pytest.fixture
def client(app):
    with app.app_context():
        connection = get_db()
        with connection:
            connection.execute(
                "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
                ("catalog.staff", "Catalog Staff", STAFF_PASSWORD_HASH, "librarian"),
            )
    client = app.test_client()
    session = client.get("/api/session").get_json()
    login = client.post(
        "/api/auth/login",
        json={"username": "catalog.staff", "password": STAFF_PASSWORD},
        headers={"X-CSRF-Token": session["csrf_token"]},
    )
    assert login.status_code == 200
    client.environ_base["HTTP_X_CSRF_TOKEN"] = login.get_json()["csrf_token"]
    return client


@pytest.fixture
def book_url(client):
    response = client.post("/api/books", json=BOOK)
    assert response.status_code == 201
    return response.headers["Location"]


def test_add_book(client):
    response = client.post("/api/books", json={**BOOK, "title": f"  {BOOK['title']}  "})

    assert response.status_code == 201
    book = response.get_json()
    assert {key: book[key] for key in BOOK} == BOOK
    assert book["is_borrowed"] is False
    assert book["borrower_name"] is None
    assert datetime.fromisoformat(book["created_at"].replace("Z", "+00:00")).tzinfo is not None
    assert response.headers["Location"] == f"/api/books/{book['id']}"
    assert client.get(response.headers["Location"]).get_json() == book


def test_cannot_borrow_the_same_book_twice(client, book_url):
    borrow_url = f"{book_url}/borrow"
    initial = client.post(borrow_url, json={"borrower_name": "  Maya  "})
    repeated = client.post(borrow_url, json={"borrower_name": "Alia"})

    assert initial.status_code == 200
    assert initial.get_json()["is_borrowed"] is True
    assert initial.get_json()["borrower_name"] == "Maya"
    assert repeated.status_code == 409
    assert repeated.get_json() == {"error": "This book is already borrowed."}
    assert client.get(book_url).get_json()["borrower_name"] == "Maya"


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("title", "   "),
        ("title", "\ud800"),
        ("author", []),
        ("category", 10),
        ("published_year", 1899),
        ("published_year", date.today().year + 1),
        ("published_year", "1969"),
        ("published_year", 1969.5),
        ("published_year", True),
    ],
)
def test_invalid_input_returns_json(client, field, invalid_value):
    response = client.post("/api/books", json={**BOOK, field: invalid_value})

    assert response.status_code == 400
    assert response.get_json()["error"]
    assert client.get("/api/books").get_json() == []


@pytest.mark.parametrize(
    "payload",
    [
        '{"title":',
        '{"title":' + "[" * 1500 + "0" + "]" * 1500 + "}",
        '{"published_year":' + "9" * 5000 + "}",
    ],
    ids=["incomplete", "deeply nested", "oversized number"],
)
def test_malformed_json_returns_clear_error(client, payload):
    response = client.post("/api/books", data=payload, content_type="application/json")

    assert response.status_code == 400
    assert response.get_json()["error"]


def test_search_by_title_or_author_and_filter_by_category(client):
    client.post("/api/books", json=BOOK)
    client.post(
        "/api/books",
        json={**BOOK, "title": "An Écho", "author": "Ada Le Guin", "category": "History"},
    )

    def titles(**query):
        response = client.get("/api/books", query_string=query)
        assert response.status_code == 200
        return [book["title"] for book in response.get_json()]

    assert titles(search=" le guin ", category="fiction") == [BOOK["title"]]
    assert titles(search="écho") == ["An Écho"]
    assert titles(search="%") == []


def test_edit_does_not_change_an_existing_loan(client, book_url):
    client.post(f"{book_url}/borrow", json={"borrower_name": "Maya"})
    edits = {**BOOK, "title": "New title", "is_borrowed": False, "borrower_name": None}
    response = client.put(book_url, json=edits)

    assert response.status_code == 200
    book = client.get(book_url).get_json()
    assert book["title"] == "New title"
    assert book["is_borrowed"] is True
    assert book["borrower_name"] == "Maya"


def test_return_is_required_to_delete_a_borrowed_book(client, book_url):
    invalid_borrow = client.post(f"{book_url}/borrow", json={"borrower_name": "  "})
    assert invalid_borrow.status_code == 400
    assert invalid_borrow.get_json()["error"]

    assert client.post(f"{book_url}/borrow", json={"borrower_name": "Maya"}).status_code == 200
    assert client.delete(book_url).status_code == 409

    returned = client.post(f"{book_url}/return")
    assert returned.status_code == 200
    assert returned.get_json()["is_borrowed"] is False
    assert returned.get_json()["borrower_name"] is None
    assert client.post(f"{book_url}/return").status_code == 409

    deleted = client.delete(book_url)
    assert deleted.status_code == 204
    assert deleted.data == b""
    assert client.get(book_url).status_code == 404


@pytest.mark.parametrize("book_id", [1, 2**63, "9" * 100, "abc"])
def test_missing_book_returns_json(client, book_id):
    response = client.get(f"/api/books/{book_id}")

    assert response.status_code == 404
    assert response.get_json() == {"error": "Book not found."}


def test_seed_can_be_rerun_without_adding_duplicates(app, client):
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed"]).exit_code == 0
    before = client.get("/api/books").get_json()
    assert len(before) == 10

    assert runner.invoke(args=["seed"]).exit_code == 0
    assert client.get("/api/books").get_json() == before


def test_accepts_preflight_from_local_frontend(client):
    response = client.options(
        "/api/books",
        headers={
            "Origin": "http://localhost:8080",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )

    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:8080"
    assert "POST" in response.headers["Access-Control-Allow-Methods"]
