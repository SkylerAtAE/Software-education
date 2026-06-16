# Better Board

A collaborative project/task board inspired by Jira — but simpler, faster, and friendlier.

## Features
- **Accounts** — register / log in; passwords hashed; login rate-limiting.
- **Teams** — create teams and invite other users by username to collaborate.
- **Multiple workflows** — each board uses a workflow template (Basic, Development,
  Support), so different boards can have different column sets.
- **Cards** — quick-add, edit (title/description), labels with colors, delete.
- **Drag & drop** — reorder cards within a column and move them between columns.
- **Comments** — discuss a card with your team in its detail panel.
- **Sidebar "branches" tree** — teams branch into their boards for quick navigation.
- **Per-column counts** and empty-state placeholders.

## Tech
- Backend: **Flask + SQLite** (`board.db`), see [app.py](app.py).
- Frontend: vanilla **HTML/CSS/JS** in [templates/](templates/) and [static/](static/).

## Run it
```bash
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
python3 app.py
```
Then open http://localhost:5001 and register an account.

## Data model
`users` · `teams` · `team_members` · `boards` · `board_columns` · `cards` · `comments`.
A user reaches everything through the teams they belong to. The database is created
and migrated automatically on startup.

## Notes
- In-memory login throttle resets on restart (fine for local use).
- Token usage for this project is tracked in [TOKEN_USAGE.md](../TOKEN_USAGE.md).
- Not yet hardened for production: add CSRF protection, HTTPS-only cookies, and a
  durable rate-limit store before deploying.
