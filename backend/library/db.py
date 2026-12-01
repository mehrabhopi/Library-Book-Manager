import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta

from flask import current_app, g


DEFAULT_LOAN_DAYS = 14
MAX_COPIES = 10_000
COPY_COLUMN = f"total_copies INTEGER NOT NULL DEFAULT 1 CHECK (total_copies BETWEEN 0 AND {MAX_COPIES})"

BOOKS_SCHEMA = f"""
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    published_year INTEGER NOT NULL CHECK (published_year >= 1900),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    {COPY_COLUMN}
)
"""

LOANS_SCHEMA = """
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER REFERENCES books(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    member_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    member_name TEXT NOT NULL,
    checked_out_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    due_date TEXT NOT NULL,
    returned_at TEXT,
    CHECK (book_id IS NOT NULL OR returned_at IS NOT NULL)
)
"""

HOLDS_SCHEMA = """
CREATE TABLE IF NOT EXISTS holds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER REFERENCES books(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    member_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    member_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'fulfilled', 'cancelled')),
    CHECK (status != 'queued' OR (book_id IS NOT NULL AND member_id IS NOT NULL))
)
"""

DIGITAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS digital_editions (
    book_id INTEGER PRIMARY KEY REFERENCES books(id) ON DELETE CASCADE,
    slug TEXT NOT NULL UNIQUE
)
"""

CANCEL_INELIGIBLE_HOLDS = """
CREATE TRIGGER IF NOT EXISTS cancel_ineligible_member_holds
AFTER UPDATE OF is_active, role ON users
WHEN OLD.role = 'member' AND (NEW.is_active = 0 OR NEW.role != 'member')
BEGIN
    UPDATE holds SET status = 'cancelled' WHERE member_id = NEW.id AND status = 'queued';
END
"""

INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS one_open_loan ON loans (book_id, member_id) WHERE returned_at IS NULL",
    "CREATE INDEX IF NOT EXISTS loans_by_member ON loans (member_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS one_queued_hold ON holds (book_id, member_id) WHERE status = 'queued'",
    "CREATE INDEX IF NOT EXISTS holds_by_member ON holds (member_id)",
)


def get_db():
    if "db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"])
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        g.db = connection
    return g.db


@contextmanager
def write_transaction():
    connection = get_db()
    connection.execute("BEGIN IMMEDIATE")
    with connection:
        yield connection


def init_db():
    with write_transaction() as connection:
        connection.execute(BOOKS_SCHEMA)
        columns = {column["name"] for column in connection.execute("PRAGMA table_info(books)")}
        if "total_copies" not in columns:
            connection.execute(f"ALTER TABLE books ADD COLUMN {COPY_COLUMN}")
        connection.execute(LOANS_SCHEMA)
        connection.execute(HOLDS_SCHEMA)
        connection.execute(DIGITAL_SCHEMA)
        for statement in INDEXES:
            connection.execute(statement)
        connection.execute(CANCEL_INELIGIBLE_HOLDS)
        connection.execute("CREATE TABLE IF NOT EXISTS library_migrations (name TEXT PRIMARY KEY)")
        migration = connection.execute("INSERT OR IGNORE INTO library_migrations VALUES ('legacy-open-loans')")
        if migration.rowcount and {"is_borrowed", "borrower_name"} <= columns:
            # Old records had no checkout date, so start their loan period at migration.
            legacy_due_date = (date.today() + timedelta(days=DEFAULT_LOAN_DAYS)).isoformat()
            connection.execute(
                """
                INSERT INTO loans (book_id, title, member_name, due_date)
                SELECT id, title, borrower_name, ? FROM books WHERE is_borrowed = 1
                """,
                (legacy_due_date,),
            )


def close_db(_error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()
