from datetime import date, timedelta

from flask import Blueprint, abort, jsonify, request

from .auth import current_user, require_roles
from .db import DEFAULT_LOAN_DAYS, get_db, write_transaction


circulation = Blueprint("circulation", __name__)
STAFF_ROLES = ("admin", "librarian")
ACCOUNT_ROLES = (*STAFF_ROLES, "member")
MAX_ID = 2**63 - 1

LOAN_ROWS = """
SELECT id, book_id, title, member_id, member_name, checked_out_at, due_date, returned_at,
    CASE WHEN returned_at IS NOT NULL THEN 'returned'
         WHEN due_date < :today THEN 'overdue'
         ELSE 'active' END AS status
FROM loans
"""

HOLD_ROWS = """
WITH queue AS (
    SELECT id, row_number() OVER (PARTITION BY book_id ORDER BY id) AS position
    FROM holds WHERE status = 'queued'
)
SELECT h.id, h.book_id, h.title, h.member_id, h.member_name, h.created_at, queue.position,
    CASE WHEN h.status != 'queued' THEN h.status
         WHEN queue.position <= b.total_copies - (
             SELECT count(*) FROM loans WHERE book_id = h.book_id AND returned_at IS NULL
         ) THEN 'ready'
         ELSE 'waiting' END AS status
FROM holds AS h
LEFT JOIN queue ON queue.id = h.id
LEFT JOIN books AS b ON b.id = h.book_id
"""


def json_object():
    try:
        payload = request.get_json(silent=True)
    except RecursionError:
        payload = None
    if not isinstance(payload, dict):
        abort(400, description="Send a valid JSON object.")
    return payload


def _valid_id(value):
    return type(value) is int and 1 <= value <= MAX_ID


def parse_path_id(raw, label):
    if len(raw) <= 19 and raw.isascii() and raw.isdecimal():
        value = int(raw)
        if _valid_id(value):
            return value
    abort(404, description=f"{label} not found.")


def _body_id(body, key, label):
    value = body.get(key)
    if not _valid_id(value):
        abort(400, description=f"Select a valid {label}.")
    return value


def _due_date(raw):
    today = date.today()
    if raw is None:
        return (today + timedelta(days=DEFAULT_LOAN_DAYS)).isoformat()
    try:
        due = date.fromisoformat(raw)
    except (TypeError, ValueError):
        abort(400, description="Due date must use YYYY-MM-DD.")
    if due.isoformat() != raw:
        abort(400, description="Due date must use YYYY-MM-DD.")
    if due < today:
        abort(400, description="Due date must be today or later.")
    return raw


def _catalog_book(connection, book_id):
    book = connection.execute(
        """
        SELECT b.id, b.title, b.total_copies, d.slug AS digital_slug
        FROM books AS b LEFT JOIN digital_editions AS d ON d.book_id = b.id
        WHERE b.id = ?
        """,
        (book_id,),
    ).fetchone()
    if book is None:
        abort(404, description="Book not found.")
    return book


def _active_member(connection, member_id):
    row = connection.execute(
        "SELECT id, display_name, is_active FROM users WHERE id = ? AND role = 'member'", (member_id,)
    ).fetchone()
    if row is None:
        abort(404, description="Member not found.")
    if not row["is_active"]:
        abort(409, description="This member account is inactive.")
    return row


def _loan_row(connection, loan_id):
    row = connection.execute(
        LOAN_ROWS + " WHERE id = :id", {"id": loan_id, "today": date.today().isoformat()}
    ).fetchone()
    if row is None:
        abort(404, description="Loan not found.")
    return row


def _hold_row(connection, hold_id):
    row = connection.execute(HOLD_ROWS + " WHERE h.id = ?", (hold_id,)).fetchone()
    if row is None:
        abort(404, description="Hold not found.")
    return row


def _has_open_loan(connection, book_id, member_id):
    return connection.execute(
        "SELECT 1 FROM loans WHERE book_id = ? AND member_id = ? AND returned_at IS NULL",
        (book_id, member_id),
    ).fetchone() is not None


def _checkout(connection, book, member_id, member_name, due_date, no_copies_message):
    book_id = book["id"]
    if book["digital_slug"] and book["total_copies"] == 0:
        abort(409, description="This edition is available online and does not require a loan.")
    if member_id is not None and _has_open_loan(connection, book_id, member_id):
        abort(409, description="This member already has an active loan for this book.")

    open_count = connection.execute(
        "SELECT count(*) FROM loans WHERE book_id = ? AND returned_at IS NULL", (book_id,)
    ).fetchone()[0]
    checked_in_copies = book["total_copies"] - open_count
    if checked_in_copies <= 0:
        abort(409, description=no_copies_message)

    reservations = connection.execute(
        "SELECT id, member_id FROM holds WHERE book_id = ? AND status = 'queued' ORDER BY id LIMIT ?",
        (book_id, checked_in_copies),
    ).fetchall()
    matched_hold = next((hold for hold in reservations if hold["member_id"] == member_id), None)
    if matched_hold is None and len(reservations) == checked_in_copies:
        abort(409, description="The available copies are reserved for earlier holds.")

    inserted = connection.execute(
        "INSERT INTO loans (book_id, title, member_id, member_name, due_date) VALUES (?, ?, ?, ?, ?)",
        (book_id, book["title"], member_id, member_name, due_date),
    )
    if matched_hold is not None:
        connection.execute("UPDATE holds SET status = 'fulfilled' WHERE id = ?", (matched_hold["id"],))
    return inserted.lastrowid


def _checkout_member(connection, book_id, member_id, due_date):
    book = _catalog_book(connection, book_id)
    member = _active_member(connection, member_id)
    loan_id = _checkout(
        connection, book, member_id, member["display_name"], due_date, "No copies are available to borrow."
    )
    return dict(_loan_row(connection, loan_id))


def checkout_registered_member(connection, book_id, member_id):
    """Check out a book for the default term within the caller's write transaction."""
    if not _valid_id(book_id):
        abort(400, description="Select a valid book.")
    return _checkout_member(connection, book_id, member_id, _due_date(None))


def checkout_legacy(connection, book_id, borrower_name):
    book = _catalog_book(connection, book_id)
    _checkout(connection, book, None, borrower_name, _due_date(None), "This book is already borrowed.")


def _mark_returned(connection, loan_id):
    connection.execute(
        "UPDATE loans SET returned_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ?", (loan_id,)
    )


def return_legacy(connection, book_id):
    _catalog_book(connection, book_id)
    open_loans = connection.execute(
        "SELECT id FROM loans WHERE book_id = ? AND returned_at IS NULL ORDER BY id LIMIT 2", (book_id,)
    ).fetchall()
    if not open_loans:
        abort(409, description="This book is already available.")
    if len(open_loans) > 1:
        abort(409, description="This book has multiple active loans. Return a specific loan instead.")
    _mark_returned(connection, open_loans[0]["id"])


@circulation.get("/loans")
@require_roles(*ACCOUNT_ROLES)
def list_loans():
    user = current_user()
    status = request.args.get("status")
    if status is not None and status not in {"active", "overdue", "returned"}:
        abort(400, description="Loan status must be active, overdue, or returned.")
    member_id = user["id"] if user["role"] == "member" else None
    rows = get_db().execute(
        "SELECT * FROM (" + LOAN_ROWS + ") WHERE (:member IS NULL OR member_id = :member)"
        " AND (:status IS NULL OR status = :status) ORDER BY id DESC",
        {"today": date.today().isoformat(), "member": member_id, "status": status},
    )
    return jsonify([dict(row) for row in rows])


@circulation.post("/loans")
@require_roles(*STAFF_ROLES)
def add_loan():
    body = json_object()
    book_id = _body_id(body, "book_id", "book")
    member_id = _body_id(body, "member_id", "member")
    due_date = _due_date(body.get("due_date"))
    with write_transaction() as connection:
        loan = _checkout_member(connection, book_id, member_id, due_date)
    return jsonify(loan), 201


@circulation.post("/books/<book_id>/self-borrow")
@require_roles("member")
def self_borrow(book_id):
    book_id = parse_path_id(book_id, "Book")
    member_id = current_user()["id"]
    with write_transaction() as connection:
        loan = checkout_registered_member(connection, book_id, member_id)
    return jsonify(loan), 201


@circulation.post("/loans/<loan_id>/return")
@require_roles(*STAFF_ROLES)
def return_loan(loan_id):
    loan_id = parse_path_id(loan_id, "Loan")
    with write_transaction() as connection:
        loan = _loan_row(connection, loan_id)
        if loan["returned_at"] is not None:
            abort(409, description="This loan has already been returned.")
        _mark_returned(connection, loan_id)
        returned = dict(_loan_row(connection, loan_id))
    return jsonify(returned)


@circulation.get("/holds")
@require_roles(*ACCOUNT_ROLES)
def list_holds():
    user = current_user()
    member_id = user["id"] if user["role"] == "member" else None
    rows = get_db().execute(
        HOLD_ROWS + " WHERE (? IS NULL OR h.member_id = ?) ORDER BY h.id", (member_id, member_id)
    )
    return jsonify([dict(row) for row in rows])


@circulation.post("/holds")
@require_roles(*ACCOUNT_ROLES)
def add_hold():
    user = current_user()
    body = json_object()
    book_id = _body_id(body, "book_id", "book")
    if user["role"] == "member":
        member_id = user["id"]
        if "member_id" in body and _body_id(body, "member_id", "member") != member_id:
            abort(403, description="You can only place holds for your own account.")
    else:
        member_id = _body_id(body, "member_id", "member")

    with write_transaction() as connection:
        book = _catalog_book(connection, book_id)
        if book["digital_slug"] and book["total_copies"] == 0:
            abort(409, description="This edition is available online and does not require a reservation.")
        member = _active_member(connection, member_id)
        if _has_open_loan(connection, book_id, member_id):
            abort(409, description="This member already has an active loan for this book.")
        queued_hold = connection.execute(
            "SELECT 1 FROM holds WHERE book_id = ? AND member_id = ? AND status = 'queued'", (book_id, member_id)
        ).fetchone()
        if queued_hold is not None:
            abort(409, description="This member already has a hold for this book.")
        inserted = connection.execute(
            "INSERT INTO holds (book_id, title, member_id, member_name) VALUES (?, ?, ?, ?)",
            (book_id, book["title"], member_id, member["display_name"]),
        )
        hold = dict(_hold_row(connection, inserted.lastrowid))
    return jsonify(hold), 201


@circulation.post("/holds/<hold_id>/cancel")
@require_roles(*ACCOUNT_ROLES)
def cancel_hold(hold_id):
    hold_id = parse_path_id(hold_id, "Hold")
    user = current_user()
    with write_transaction() as connection:
        hold = _hold_row(connection, hold_id)
        if user["role"] == "member" and hold["member_id"] != user["id"]:
            abort(404, description="Hold not found.")
        if hold["status"] not in {"ready", "waiting"}:
            abort(409, description="This hold is already closed.")
        connection.execute("UPDATE holds SET status = 'cancelled' WHERE id = ?", (hold_id,))
        cancelled = dict(_hold_row(connection, hold_id))
    return jsonify(cancelled)
