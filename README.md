# Library Book Manager

Library Book Manager is a catalog, lending, and reservation system for a single library. It tracks physical copy counts, due dates, and circulation history, and gives staff and members different permissions.

## Run locally

Install Python 3.10 or newer and Node.js with npm 9 or newer. Run these commands from the repository root.

On Windows (PowerShell):

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements-dev.txt
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -m flask --app backend.library seed
.\.venv\Scripts\python.exe -m flask --app backend.library seed-digital
.\.venv\Scripts\python.exe -m flask --app backend.library create-user --username admin --display-name "Library Admin" --role admin
.\.venv\Scripts\python.exe -m flask --app backend.library run
```

On macOS or Linux:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements-dev.txt
npm --prefix frontend ci
.venv/bin/python -m flask --app backend.library seed
.venv/bin/python -m flask --app backend.library seed-digital
.venv/bin/python -m flask --app backend.library create-user --username admin --display-name "Library Admin" --role admin
.venv/bin/python -m flask --app backend.library run
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) to see the catalog. `seed` adds 10 sample print records, and `seed-digital` adds 10 public-domain titles with PDFs. Both commands are safe to rerun. `create-user` prompts for a password. Run it once to bootstrap the first admin, then use the Users screen to manage staff and member accounts. Visitors can create their own member accounts. Flask serves the AngularJS pages and their local assets, including Bootstrap Reboot. It stores data in `backend/instance/library.sqlite3` by default.

## Digital reading

Use **Format → Online PDFs** to find digital titles. Open a title to see its cover and reading guide, then read or download the complete PDF. The bundled editions retain their Project Gutenberg notices and licenses, and each record links to the original text and source edition. Digital-only records have zero physical copies and can be read without a reservation or account. [Project Gutenberg license](https://www.gutenberg.org/policy/license)

## Roles and circulation

| Role | Access |
| --- | --- |
| Visitor | Browse the catalog, read PDFs, and start a loan while creating a member account |
| Member | Borrow available copies, see personal loans and due dates, reserve books, and cancel personal reservations |
| Librarian | Maintain the catalog and copy counts, check books out to members, record returns, and manage the reservation queue |
| Admin | Use all staff functions and manage accounts, roles, and account status |

Checkout defaults to a 14-day loan. A member can hold a position in a title's reservation queue while no copy is available. When a copy becomes available, the next member in the queue can check it out. The system keeps returned loans and completed reservations in history. It blocks deletion while a title has an open loan or reservation.

Visitors choose **Borrow** on a title with an available physical copy and provide a name, phone number, address, username, and password. The account and loan are recorded together. The visitor is signed in as a member and can use the same credentials on later visits. The library administrator can review member contact details in Users.

## Run the tests

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests
```

On macOS or Linux, use `.venv/bin/python -m pytest backend/tests`. Tests use isolated SQLite databases.

## Project structure

- `backend/` contains the Flask application, SQLite persistence, account and lending rules, seed command, and API tests.
- `frontend/` contains the AngularJS catalog, circulation and account screens, and shared API services.

The catalog supports title and author search, category filtering, and sorting. The API checks current account roles and enforces lending and reservation rules inside SQLite write transactions. Public catalog responses include stock counts. Staff can see borrower details, and members can see their own records after signing in.

Rethink Sans and Hedvig Letters Serif are served locally. Their SIL Open Font License text is included in `frontend/assets/fonts/`.

## API

Use `Content-Type: application/json` when sending a request body. First request `/api/session`, then pass its `csrf_token` as `X-CSRF-Token` on write requests. Keep the returned session cookie and use the fresh token returned at sign-in or sign-out. Fields for creating or replacing a book include `title`, `author`, `category`, `published_year`, and `total_copies`. `category` is optional. `published_year` is an integer from 1900 through the current year. Errors contain a readable `error` message.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/session` | Read the current user and CSRF token |
| POST | `/api/auth/register` | Create a member account and optionally borrow a book in the same request |
| POST | `/api/auth/login`, `/api/auth/logout` | Sign in and sign out |
| POST | `/api/auth/password` | Change the signed-in account password |
| GET | `/api/members` | List active members for staff checkout |
| GET, POST | `/api/users` | List and create accounts as admin |
| PUT | `/api/users/<id>` | Update an account as admin |
| GET | `/api/books` | List books, with optional `search` and `category` query parameters |
| POST | `/api/books` | Create a book |
| GET | `/api/books/<id>` | Read one book |
| PUT | `/api/books/<id>` | Update book details |
| DELETE | `/api/books/<id>` | Remove a book without open loans or reservations and return `204` |
| GET, POST | `/api/loans` | List permitted loans or check a book out to a member |
| POST | `/api/books/<id>/self-borrow` | Borrow a copy as a signed-in member |
| POST | `/api/loans/<id>/return` | Record a return |
| GET, POST | `/api/holds` | List permitted reservations or place a reservation |
| POST | `/api/holds/<id>/cancel` | Cancel a reservation |

## With more time

Give each physical copy a scannable barcode and add pickup and overdue reminders.
