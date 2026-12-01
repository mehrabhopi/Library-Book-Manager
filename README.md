# Library Book Manager

Library Book Manager is a small catalog and circulation app for a single library. Librarians can search and filter the collection, maintain book records, and see who has each book on loan.

## Run locally

Install Python 3.10 or newer and Node.js with npm 9 or newer. Run these commands from the repository root.

On Windows (PowerShell):

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -m flask --app backend.library seed
.\.venv\Scripts\python.exe -m flask --app backend.library run
```

On macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
.venv/bin/python -m flask --app backend.library seed
.venv/bin/python -m flask --app backend.library run
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) to see the catalog. The `seed` command adds 10 sample records and is safe to rerun. Flask serves the AngularJS pages and their local assets, including Bootstrap Reboot. It stores data in `backend/instance/library.sqlite3` by default.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests
```

On macOS or Linux, use `.venv/bin/python -m pytest backend/tests`. Tests use isolated SQLite databases.

## Project structure

- `backend/` contains the Flask application, SQLite persistence, seed command, and API tests.
- `frontend/` contains the AngularJS screens and the shared service that calls the API.

The catalog supports title and author search, category filtering, and sorting. A loan records the borrower's name against the book. A loan must be returned before the same book can be borrowed again or deleted. The database enforces these rules within the write operation so overlapping requests cannot bypass them.

Rethink Sans and Hedvig Letters Serif are served locally. Their SIL Open Font License text is included in `frontend/assets/fonts/`.

## API

Use `Content-Type: application/json` when sending a request body. Fields for creating or replacing a book are `title`, `author`, `category`, and `published_year`. `category` is optional. `published_year` is an integer from 1900 through the current year. Errors contain a readable `error` message.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/books` | List books, with optional `search` and `category` query parameters |
| POST | `/api/books` | Create a book |
| GET | `/api/books/<id>` | Read one book |
| PUT | `/api/books/<id>` | Update book details |
| DELETE | `/api/books/<id>` | Remove an available book and return `204` |
| POST | `/api/books/<id>/borrow` | Borrow a book with `{"borrower_name":"…"}` |
| POST | `/api/books/<id>/return` | Return a borrowed book |

## With more time

Keep a loan history with checkout and return dates, then add staff accounts so circulation activity can be attributed to the person who recorded it.
