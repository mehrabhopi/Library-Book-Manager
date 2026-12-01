from backend.library import create_app
from backend.library.digital import EDITIONS


def test_digital_seed_is_repeatable_and_serves_all_ten_editions(tmp_path):
    app = create_app({"TESTING": True, "DATABASE": str(tmp_path / "library.sqlite3")})
    runner = app.test_cli_runner()
    assert runner.invoke(args=["seed"]).exit_code == 0
    first = runner.invoke(args=["seed-digital"])
    assert first.exit_code == 0, first.output
    assert "Added 10" in first.output
    repeat = runner.invoke(args=["seed-digital"])
    assert repeat.exit_code == 0, repeat.output
    assert "Added 0" in repeat.output

    client = app.test_client()
    catalog = client.get("/api/books").get_json()
    digital_books = [book for book in catalog if "digital" in book]
    assert len(catalog) == 20
    assert len(digital_books) == 10
    assert {book["digital"]["slug"] for book in digital_books} == set(EDITIONS)
    for book in digital_books:
        assert book["total_copies"] == book["available_copies"] == 0
        public_record = client.get(f"/api/books/{book['id']}").get_json()
        assert public_record["digital"] == book["digital"]
        file = client.get(book["digital"]["pdf_url"], headers={"Range": "bytes=0-4"})
        assert file.status_code == 206
        assert file.mimetype == "application/pdf"
        assert file.data == b"%PDF-"
        source = client.get(book["digital"]["source_text_url"])
        assert source.status_code == 200
        assert "PROJECT GUTENBERG EBOOK" in source.get_data(as_text=True).upper()
