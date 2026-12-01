import json
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext

from .db import write_transaction


with Path(__file__).with_name("digital_catalog.json").open(encoding="utf-8") as catalog:
    EDITIONS = {entry["slug"]: entry for entry in json.load(catalog)}


def edition_links(slug):
    return {
        "slug": slug,
        "pdf_url": f"/assets/ebooks/{slug}.pdf",
        "source_url": EDITIONS[slug]["source_url"],
        "source_text_url": f"/assets/ebooks/{slug}.txt",
    }


@click.command("seed-digital")
@with_appcontext
def seed_digital_command():
    """Add the bundled public-domain reading collection to the catalog."""
    directory = Path(current_app.static_folder) / "ebooks"
    missing = [slug for slug in EDITIONS if not all(
        (directory / f"{slug}.{extension}").is_file() for extension in ("pdf", "txt")
    )]
    if missing:
        raise click.ClickException("Missing bundled files for: " + ", ".join(missing))

    added = 0
    with write_transaction() as connection:
        existing_slugs = {row["slug"] for row in connection.execute("SELECT slug FROM digital_editions")}
        for slug, edition in EDITIONS.items():
            if slug in existing_slugs:
                continue
            title, author = edition["title"], edition["author"]
            existing_book = connection.execute(
                """
                SELECT b.id FROM books AS b LEFT JOIN digital_editions AS d ON d.book_id = b.id
                WHERE casefold(b.title) = ? AND casefold(b.author) = ? AND d.book_id IS NULL
                ORDER BY b.id LIMIT 1
                """,
                (title.casefold(), author.casefold()),
            ).fetchone()
            if existing_book is None:
                inserted = connection.execute(
                    "INSERT INTO books (title, author, category, published_year, total_copies) VALUES (?, ?, ?, ?, 0)",
                    (title, author, edition["category"], edition["published_year"]),
                )
                book_id = inserted.lastrowid
            else:
                book_id = existing_book["id"]
            connection.execute("INSERT INTO digital_editions (book_id, slug) VALUES (?, ?)", (book_id, slug))
            added += 1
    click.echo(f"Added {added} digital edition(s).")
