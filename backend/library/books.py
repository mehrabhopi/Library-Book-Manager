from datetime import date

from flask import Blueprint, abort, current_app, jsonify, request, url_for

from .auth import current_user, require_roles
from .circulation import STAFF_ROLES, checkout_legacy, json_object, parse_path_id, return_legacy
from .db import MAX_COPIES, get_db, write_transaction
from .digital import edition_links


books = Blueprint("books", __name__)
BOOK_PATH = "/books/<book_id>"
BOOK_SUMMARY = """
WITH open_loans AS (
    SELECT book_id, count(*) AS total, min(member_name) AS borrower_name
    FROM loans WHERE returned_at IS NULL GROUP BY book_id
), queued_holds AS (
    SELECT book_id, count(*) AS total
    FROM holds WHERE status = 'queued' GROUP BY book_id
)
SELECT b.id, b.title, b.author, b.category, b.published_year, b.created_at, b.total_copies,
    max(b.total_copies - coalesce(l.total, 0) - coalesce(h.total, 0), 0) AS available_copies,
    coalesce(l.total, 0) AS loan_count,
    coalesce(h.total, 0) AS on_hold_count,
    CASE WHEN l.total = 1 THEN l.borrower_name END AS borrower_name, d.slug AS digital_slug
FROM books AS b
LEFT JOIN open_loans AS l ON l.book_id = b.id
LEFT JOIN queued_holds AS h ON h.book_id = b.id
LEFT JOIN digital_editions AS d ON d.book_id = b.id
"""


@books.url_value_preprocessor
def parse_book_id(_endpoint, values):
    if values is not None and "book_id" in values:
        values["book_id"] = parse_path_id(values["book_id"], "Book")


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
    payload = json_object()
    title = _text(payload, "title", "Title", 200)
    author = _text(payload, "author", "Author", 200)
    category = _text(payload, "category", "Category", 80, required=False)
    year = payload.get("published_year")
    current_year = date.today().year
    if type(year) is not int or not 1900 <= year <= current_year:
        abort(400, description=f"Published year must be a whole number from 1900 to {current_year}.")
    total_copies = payload.get("total_copies")
    if "total_copies" in payload and (type(total_copies) is not int or not 0 <= total_copies <= MAX_COPIES):
        abort(400, description=f"Total copies must be a whole number from 0 to {MAX_COPIES:,}.")
    return title, author, category, year, total_copies


def _is_staff():
    user = current_user()
    return user is not None and user["role"] in STAFF_ROLES


def _serialize(row, include_borrower):
    book = dict(row)
    slug = book.pop("digital_slug")
    if slug is not None:
        book["digital"] = edition_links(slug)
    book["is_borrowed"] = book["loan_count"] > 0
    if not include_borrower:
        book.pop("borrower_name")
    return book


def _find_book(connection, book_id, include_borrower=True):
    row = connection.execute(BOOK_SUMMARY + " WHERE b.id = ?", (book_id,)).fetchone()
    if row is None:
        abort(404, description="Book not found.")
    return _serialize(row, include_borrower)


@books.get("/books")
def list_books():
    search = request.args.get("search", "").strip().casefold()
    category = request.args.get("category", "").strip().casefold()
    rows = get_db().execute(
        BOOK_SUMMARY + """
        WHERE (? = '' OR instr(casefold(b.title), ?) > 0 OR instr(casefold(b.author), ?) > 0)
          AND (? = '' OR casefold(b.category) = ?)
        ORDER BY b.id
        """,
        (search, search, search, category, category),
    )
    include_borrower = _is_staff()
    return jsonify([_serialize(row, include_borrower) for row in rows])


@books.post("/books")
@require_roles(*STAFF_ROLES)
def add_book():
    fields = _book_fields()
    with write_transaction() as connection:
        inserted = connection.execute(
            """
            INSERT INTO books (title, author, category, published_year, total_copies)
            VALUES (?, ?, ?, ?, coalesce(?, 1))
            """,
            fields,
        )
        book = _find_book(connection, inserted.lastrowid)
    location = url_for("books.get_book", book_id=book["id"])
    return jsonify(book), 201, {"Location": location}


@books.get(BOOK_PATH)
def get_book(book_id):
    return jsonify(_find_book(get_db(), book_id, _is_staff()))


@books.put(BOOK_PATH)
@require_roles(*STAFF_ROLES)
def edit_book(book_id):
    title, author, category, year, total_copies = _book_fields()
    with write_transaction() as connection:
        current = _find_book(connection, book_id)
        if current.get("digital") and (title.casefold(), author.casefold()) != (
            current["title"].casefold(), current["author"].casefold()
        ):
            abort(409, description="The title and author identify the linked PDF edition and cannot be changed.")
        if total_copies is not None and total_copies < current["loan_count"]:
            abort(409, description="Total copies cannot be lower than the number currently on loan.")
        connection.execute(
            """
            UPDATE books SET title = ?, author = ?, category = ?, published_year = ?,
                total_copies = coalesce(?, total_copies)
            WHERE id = ?
            """,
            (title, author, category, year, total_copies, book_id),
        )
        book = _find_book(connection, book_id)
    return jsonify(book)


@books.delete(BOOK_PATH)
@require_roles(*STAFF_ROLES)
def delete_book(book_id):
    with write_transaction() as connection:
        book = _find_book(connection, book_id)
        if book["loan_count"]:
            abort(409, description="Return all copies of this book before deleting it.")
        if book["on_hold_count"]:
            abort(409, description="Clear all active holds for this book before deleting it.")
        connection.execute("DELETE FROM books WHERE id = ?", (book_id,))
    return current_app.response_class(status=204, mimetype="application/json")


@books.post(f"{BOOK_PATH}/borrow")
@require_roles(*STAFF_ROLES)
def borrow_book(book_id):
    borrower_name = _text(json_object(), "borrower_name", "Borrower name", 120)
    with write_transaction() as connection:
        checkout_legacy(connection, book_id, borrower_name)
        book = _find_book(connection, book_id)
    return jsonify(book)


@books.post(f"{BOOK_PATH}/return")
@require_roles(*STAFF_ROLES)
def return_book(book_id):
    with write_transaction() as connection:
        return_legacy(connection, book_id)
        book = _find_book(connection, book_id)
    return jsonify(book)
