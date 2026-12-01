from datetime import date

from flask import Blueprint, abort, current_app, jsonify, request, url_for

from .db import get_db


books = Blueprint("books", __name__)
BOOK_PATH = "/books/<book_id>"
MAX_BOOK_ID = 2**63 - 1


@books.url_value_preprocessor
def parse_book_id(_endpoint, values):
    if values is None or "book_id" not in values:
        return

    raw = values["book_id"]
    if len(raw) > 19 or not raw.isascii() or not raw.isdecimal():
        abort(404, description="Book not found.")

    book_id = int(raw)
    if not 1 <= book_id <= MAX_BOOK_ID:
        abort(404, description="Book not found.")
    values["book_id"] = book_id


def _json_body():
    try:
        payload = request.get_json(silent=True)
    except RecursionError:
        payload = None
    if not isinstance(payload, dict):
        abort(400, description="Send a valid JSON object.")
    return payload


def _text(payload, key, label, limit, required=True):
    value = payload.get(key, "")
    if not isinstance(value, str):
        abort(400, description=f"{label} must be text.")

    value = value.strip()
    if required and not value:
        abort(400, description=f"{label} is required.")
    if len(value) > limit:
        abort(400, description=f"{label} must be at most {limit} characters.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        abort(400, description=f"{label} contains invalid characters.")
    if "\x00" in value:
        abort(400, description=f"{label} contains invalid characters.")
    return value


def _book_fields():
    payload = _json_body()
    title = _text(payload, "title", "Title", 200)
    author = _text(payload, "author", "Author", 200)
    category = _text(payload, "category", "Category", 80, required=False)
    year = payload.get("published_year")
    current_year = date.today().year
    if type(year) is not int or not 1900 <= year <= current_year:
        abort(400, description=f"Published year must be a whole number from 1900 to {current_year}.")
    return title, author, category, year


def _serialize(row):
    book = dict(row)
    book["is_borrowed"] = bool(book["is_borrowed"])
    return book


def _find_book(connection, book_id):
    row = connection.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if row is None:
        abort(404, description="Book not found.")
    return _serialize(row)


@books.get("/books")
def list_books():
    search = request.args.get("search", "").strip().casefold()
    category = request.args.get("category", "").strip().casefold()
    rows = get_db().execute(
        """
        SELECT * FROM books
        WHERE (? = '' OR instr(casefold(title), ?) > 0 OR instr(casefold(author), ?) > 0)
          AND (? = '' OR casefold(category) = ?)
        ORDER BY id
        """,
        (search, search, search, category, category),
    )
    return jsonify([_serialize(row) for row in rows])


@books.post("/books")
def add_book():
    fields = _book_fields()
    connection = get_db()
    with connection:
        inserted = connection.execute(
            "INSERT INTO books (title, author, category, published_year) VALUES (?, ?, ?, ?)", fields
        )
        book = _find_book(connection, inserted.lastrowid)
    location = url_for("books.get_book", book_id=book["id"])
    return jsonify(book), 201, {"Location": location}


@books.get(BOOK_PATH)
def get_book(book_id):
    return jsonify(_find_book(get_db(), book_id))


@books.put(BOOK_PATH)
def edit_book(book_id):
    fields = _book_fields()
    connection = get_db()
    with connection:
        connection.execute(
            "UPDATE books SET title = ?, author = ?, category = ?, published_year = ? WHERE id = ?",
            (*fields, book_id),
        )
        book = _find_book(connection, book_id)
    return jsonify(book)


@books.delete(BOOK_PATH)
def delete_book(book_id):
    connection = get_db()
    with connection:
        deleted = connection.execute(
            "DELETE FROM books WHERE id = ? AND is_borrowed = 0", (book_id,)
        )
        if deleted.rowcount == 0:
            _find_book(connection, book_id)
            abort(409, description="Return this book before deleting it.")
    return current_app.response_class(status=204, mimetype="application/json")


def _change_loan(book_id, borrower_name, conflict_message):
    is_borrowed = borrower_name is not None
    connection = get_db()
    with connection:
        updated = connection.execute(
            """
            UPDATE books SET is_borrowed = ?, borrower_name = ?
            WHERE id = ? AND is_borrowed = ?
            """,
            (is_borrowed, borrower_name, book_id, not is_borrowed),
        )
        book = _find_book(connection, book_id)
        if updated.rowcount == 0:
            abort(409, description=conflict_message)
    return jsonify(book)


@books.post(f"{BOOK_PATH}/borrow")
def borrow_book(book_id):
    borrower_name = _text(_json_body(), "borrower_name", "Borrower name", 120)
    return _change_loan(book_id, borrower_name, "This book is already borrowed.")


@books.post(f"{BOOK_PATH}/return")
def return_book(book_id):
    return _change_loan(book_id, None, "This book is already available.")
