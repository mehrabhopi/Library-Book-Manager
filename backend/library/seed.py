import click

from flask.cli import with_appcontext

from .db import get_db


SAMPLE_BOOKS = (
    ("The Hobbit", "J. R. R. Tolkien", "Fiction", 1937),
    ("Nineteen Eighty-Four", "George Orwell", "Fiction", 1949),
    ("To Kill a Mockingbird", "Harper Lee", "Fiction", 1960),
    ("The Left Hand of Darkness", "Ursula K. Le Guin", "Fiction", 1969),
    ("Cosmos", "Carl Sagan", "Science", 1980),
    ("A Brief History of Time", "Stephen Hawking", "Science", 1988),
    ("The Selfish Gene", "Richard Dawkins", "Science", 1976),
    ("The Guns of August", "Barbara W. Tuchman", "History", 1962),
    ("The Warmth of Other Suns", "Isabel Wilkerson", "History", 2010),
    ("The Diary of a Young Girl", "Anne Frank", "Biography", 1947),
)


@click.command("seed")
@with_appcontext
def seed_command():
    """Add the sample titles that are missing from the catalog."""
    connection = get_db()
    with connection:
        inserted = connection.executemany(
            """
            INSERT INTO books (title, author, category, published_year)
            SELECT ?, ?, ?, ?
            WHERE NOT EXISTS (
                SELECT 1 FROM books WHERE casefold(title) = ? AND casefold(author) = ?
            )
            """,
            (
                (title, author, category, year, title.casefold(), author.casefold())
                for title, author, category, year in SAMPLE_BOOKS
            ),
        )
    click.echo(f"Added {inserted.rowcount} sample book(s).")
