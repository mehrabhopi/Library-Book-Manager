import sqlite3

from flask import current_app, g


SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    published_year INTEGER NOT NULL CHECK (published_year >= 1900),
    is_borrowed INTEGER NOT NULL DEFAULT 0 CHECK (is_borrowed IN (0, 1)),
    borrower_name TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (
        (is_borrowed = 0 AND borrower_name IS NULL)
        OR (is_borrowed = 1 AND borrower_name IS NOT NULL AND length(borrower_name) > 0)
    )
);
"""


def get_db():
    if "db" not in g:
        connection = sqlite3.connect(current_app.config["DATABASE"])
        connection.row_factory = sqlite3.Row
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        g.db = connection
    return g.db


def init_db():
    get_db().executescript(SCHEMA)


def close_db(_error):
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()
