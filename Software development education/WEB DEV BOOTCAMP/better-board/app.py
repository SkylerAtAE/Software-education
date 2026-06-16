"""Better Board — a collaborative Kanban tool.

Backend: Flask + SQLite. Users register / log in, belong to one or more teams,
and each team owns boards. A board has its own workflow (its set of columns),
cards, and per-card comments. Everything a user can see is reached through the
teams they belong to.

Data model
----------
users         : accounts (id, username, password_hash)
teams         : a group of collaborators (id, name, owner_id)
team_members  : which users are in which team (team_id, user_id, role)
boards        : a workflow owned by a team (id, team_id, name, owner_id)
board_columns : the columns of a board's workflow (id, board_id, key, label, position)
cards         : a card on a board (id, board_id, title, description, col, position, labels, user_id)
comments      : a comment on a card (id, card_id, user_id, body, created_at)
"""

import json
import os
import secrets
import time
import sqlite3
from functools import wraps

from flask import (
    Flask, jsonify, render_template, request, abort, g, session,
    redirect, url_for,
)
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)

HERE = os.path.dirname(__file__)


def load_secret_key():
    """Return a stable secret key for signing session cookies.

    Prefers the SECRET_KEY environment variable; otherwise generates one and
    caches it in a gitignored file so sessions survive restarts.
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key

    key_file = os.path.join(HERE, ".secret_key")
    if os.path.exists(key_file):
        with open(key_file, "r", encoding="utf-8") as f:
            return f.read().strip()

    key = secrets.token_hex(32)
    with open(key_file, "w", encoding="utf-8") as f:
        f.write(key)
    return key


app.secret_key = load_secret_key()

# Cookie hardening. HTTPONLY/SAMESITE are always-safe defaults; SECURE (cookie
# only sent over HTTPS) is enabled in production, where the host sets
# PRODUCTION=1 — leaving it off locally so plain-HTTP testing still works.
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("PRODUCTION") == "1",
)

DB_FILE = os.path.join(HERE, "board.db")

MIN_PASSWORD_LENGTH = 8

# Login throttle (in-memory; resets on restart).
MAX_LOGIN_FAILURES = 5
LOGIN_LOCKOUT_SECONDS = 300
_login_failures = {}

# The label palette (shared across all boards).
LABELS = [
    {"key": "bug", "name": "Bug", "color": "#de350b"},
    {"key": "feature", "name": "Feature", "color": "#00875a"},
    {"key": "urgent", "name": "Urgent", "color": "#ff8b00"},
    {"key": "idea", "name": "Idea", "color": "#5243aa"},
]
LABEL_KEYS = {label["key"] for label in LABELS}

# Workflow templates: each board is created from one of these, defining its
# columns. This is how a board can have a different workflow from another.
WORKFLOW_TEMPLATES = {
    "basic": {
        "name": "Basic",
        "columns": [("todo", "To Do"), ("doing", "In Progress"), ("done", "Done")],
    },
    "dev": {
        "name": "Development",
        "columns": [
            ("backlog", "Backlog"),
            ("progress", "In Progress"),
            ("review", "In Review"),
            ("done", "Done"),
        ],
    },
    "support": {
        "name": "Support",
        "columns": [
            ("new", "New"),
            ("triage", "Triage"),
            ("working", "Working"),
            ("resolved", "Resolved"),
        ],
    },
}
DEFAULT_TEMPLATE = "basic"

# Starter cards for a brand-new personal board (keys match the basic workflow).
STARTER_CARDS = [
    {"title": "Welcome to your board!", "description": "Double-click a card to edit it, add labels, or comment.", "col": "todo", "labels": ["idea"]},
    {"title": "Invite a teammate", "description": "Use “Invite” in the sidebar to share this team's boards.", "col": "todo", "labels": []},
    {"title": "Create another workflow", "description": "Use “+ Board” to start a board with a different set of columns.", "col": "doing", "labels": ["feature"]},
]


# --- Database helpers -------------------------------------------------------

def get_db():
    """Return a per-request SQLite connection (rows behave like dicts)."""
    if "db" not in g:
        g.db = sqlite3.connect(DB_FILE)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def clean_labels(raw):
    if not isinstance(raw, list):
        return []
    return [key for key in raw if key in LABEL_KEYS]


def row_to_card(row):
    return {
        "id": row["id"],
        "board_id": row["board_id"],
        "title": row["title"],
        "description": row["description"],
        "column": row["col"],
        "position": row["position"],
        "labels": json.loads(row["labels"]),
    }


# --- Schema + migration -----------------------------------------------------

def init_db():
    """Create tables if needed and migrate older data into teams/boards."""
    db = sqlite3.connect(DB_FILE)
    db.row_factory = sqlite3.Row

    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            username      TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS teams (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            name     TEXT NOT NULL,
            owner_id INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_members (
            team_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role    TEXT NOT NULL DEFAULT 'member',
            PRIMARY KEY (team_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS boards (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            team_id  INTEGER NOT NULL,
            name     TEXT NOT NULL,
            owner_id INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS board_columns (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER NOT NULL,
            key      TEXT NOT NULL,
            label    TEXT NOT NULL,
            position INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS cards (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            col         TEXT NOT NULL,
            position    INTEGER NOT NULL DEFAULT 0,
            labels      TEXT NOT NULL DEFAULT '[]',
            user_id     INTEGER,
            board_id    INTEGER
        );
        CREATE TABLE IF NOT EXISTS comments (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id    INTEGER NOT NULL,
            user_id    INTEGER NOT NULL,
            body       TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )

    # Migrate older schemas: ensure cards has user_id and board_id columns.
    card_cols = [r[1] for r in db.execute("PRAGMA table_info(cards)").fetchall()]
    if "user_id" not in card_cols:
        db.execute("ALTER TABLE cards ADD COLUMN user_id INTEGER")
    if "board_id" not in card_cols:
        db.execute("ALTER TABLE cards ADD COLUMN board_id INTEGER")
    db.commit()

    # Any user without a team gets a personal workspace; their existing cards
    # (board_id IS NULL) move into the new board.
    for user in db.execute("SELECT id, username FROM users").fetchall():
        has_team = db.execute(
            "SELECT 1 FROM team_members WHERE user_id = ?", (user["id"],)
        ).fetchone()
        if has_team:
            continue
        board_id = create_personal_workspace(db, user["id"], user["username"])
        moved = db.execute(
            "UPDATE cards SET board_id = ? WHERE user_id = ? AND board_id IS NULL",
            (board_id, user["id"]),
        ).rowcount
        if moved == 0:
            seed_starter_cards(db, board_id, user["id"])
    db.commit()
    db.close()


def add_workflow_columns(db, board_id, template_key):
    """Populate a board's columns from a workflow template."""
    template = WORKFLOW_TEMPLATES.get(template_key, WORKFLOW_TEMPLATES[DEFAULT_TEMPLATE])
    for position, (key, label) in enumerate(template["columns"]):
        db.execute(
            "INSERT INTO board_columns (board_id, key, label, position) VALUES (?, ?, ?, ?)",
            (board_id, key, label, position),
        )


def create_board(db, team_id, name, owner_id, template_key=DEFAULT_TEMPLATE):
    """Create a board under a team and give it the template's columns."""
    cursor = db.execute(
        "INSERT INTO boards (team_id, name, owner_id) VALUES (?, ?, ?)",
        (team_id, name, owner_id),
    )
    board_id = cursor.lastrowid
    add_workflow_columns(db, board_id, template_key)
    return board_id


def create_personal_workspace(db, user_id, username):
    """Create a user's personal team + default board, return the board id."""
    cursor = db.execute(
        "INSERT INTO teams (name, owner_id) VALUES (?, ?)",
        (f"{username}'s Team", user_id),
    )
    team_id = cursor.lastrowid
    db.execute(
        "INSERT INTO team_members (team_id, user_id, role) VALUES (?, ?, 'owner')",
        (team_id, user_id),
    )
    return create_board(db, team_id, "My Board", user_id, DEFAULT_TEMPLATE)


def seed_starter_cards(db, board_id, user_id):
    position_by_column = {}
    for card in STARTER_CARDS:
        col = card["col"]
        pos = position_by_column.get(col, 0)
        position_by_column[col] = pos + 1
        db.execute(
            "INSERT INTO cards (title, description, col, position, labels, user_id, board_id) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (card["title"], card["description"], col, pos, json.dumps(card["labels"]), user_id, board_id),
        )


# --- Access control ---------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            if request.path.startswith("/api/"):
                abort(401)
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def current_user_id():
    return session["user_id"]


def require_team_member(db, team_id):
    """Abort 403 unless the current user belongs to this team."""
    row = db.execute(
        "SELECT 1 FROM team_members WHERE team_id = ? AND user_id = ?",
        (team_id, current_user_id()),
    ).fetchone()
    if row is None:
        abort(403, description="You are not a member of this team.")


def require_board_access(db, board_id):
    """Abort unless the current user can access this board; return the board."""
    board = db.execute("SELECT * FROM boards WHERE id = ?", (board_id,)).fetchone()
    if board is None:
        abort(404, description="Board not found.")
    require_team_member(db, board["team_id"])
    return board


def card_with_access(db, card_id):
    """Return a card the current user can access, or abort."""
    row = db.execute(
        """
        SELECT c.* FROM cards c
        JOIN boards b ON b.id = c.board_id
        JOIN team_members tm ON tm.team_id = b.team_id
        WHERE c.id = ? AND tm.user_id = ?
        """,
        (card_id, current_user_id()),
    ).fetchone()
    if row is None:
        abort(404, description="Card not found.")
    return row


def board_column_keys(db, board_id):
    rows = db.execute(
        "SELECT key FROM board_columns WHERE board_id = ? ORDER BY position", (board_id,)
    ).fetchall()
    return [r["key"] for r in rows]


# --- Auth throttle ----------------------------------------------------------

def _recent_failures(ip):
    cutoff = time.monotonic() - LOGIN_LOCKOUT_SECONDS
    recent = [t for t in _login_failures.get(ip, []) if t > cutoff]
    _login_failures[ip] = recent
    return recent


def is_locked_out(ip):
    return len(_recent_failures(ip)) >= MAX_LOGIN_FAILURES


def record_login_failure(ip):
    _recent_failures(ip).append(time.monotonic())


def clear_login_failures(ip):
    _login_failures.pop(ip, None)


# --- Auth routes ------------------------------------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""

    if not username or not password:
        return render_template("register.html", error="Username and password are required.")
    if len(password) < MIN_PASSWORD_LENGTH:
        return render_template(
            "register.html", error=f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        )

    db = get_db()
    if db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone():
        return render_template("register.html", error="That username is taken.")

    cursor = db.execute(
        "INSERT INTO users (username, password_hash) VALUES (?, ?)",
        (username, generate_password_hash(password)),
    )
    user_id = cursor.lastrowid

    # Legacy single-user data may have unowned cards; the first user claims them.
    db.execute("UPDATE cards SET user_id = ? WHERE user_id IS NULL", (user_id,))

    board_id = create_personal_workspace(db, user_id, username)
    moved = db.execute(
        "UPDATE cards SET board_id = ? WHERE user_id = ? AND board_id IS NULL",
        (board_id, user_id),
    ).rowcount
    if moved == 0:
        seed_starter_cards(db, board_id, user_id)
    db.commit()

    session["user_id"] = user_id
    session["username"] = username
    return redirect(url_for("index"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    ip = request.remote_addr or "unknown"
    if is_locked_out(ip):
        return render_template(
            "login.html", error="Too many failed attempts. Please wait a few minutes."
        )

    username = (request.form.get("username") or "").strip()
    password = request.form.get("password") or ""

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if user is None or not check_password_hash(user["password_hash"], password):
        record_login_failure(ip)
        return render_template("login.html", error="Wrong username or password.")

    clear_login_failures(ip)
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    return redirect(url_for("index"))


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


# --- Page -------------------------------------------------------------------

@app.route("/")
@login_required
def index():
    return render_template(
        "index.html",
        labels=LABELS,
        username=session.get("username"),
        templates=[{"key": k, "name": v["name"]} for k, v in WORKFLOW_TEMPLATES.items()],
    )


# --- Workspace (the sidebar "branches" tree) --------------------------------

@app.route("/api/workspace", methods=["GET"])
@login_required
def get_workspace():
    """Return every team the user is in, with that team's boards and members."""
    db = get_db()
    uid = current_user_id()

    teams = db.execute(
        """
        SELECT t.id, t.name, t.owner_id
        FROM teams t
        JOIN team_members tm ON tm.team_id = t.id
        WHERE tm.user_id = ?
        ORDER BY t.id
        """,
        (uid,),
    ).fetchall()

    result = []
    for team in teams:
        boards = db.execute(
            "SELECT id, name FROM boards WHERE team_id = ? ORDER BY id", (team["id"],)
        ).fetchall()
        members = db.execute(
            """
            SELECT u.username, tm.role
            FROM team_members tm
            JOIN users u ON u.id = tm.user_id
            WHERE tm.team_id = ?
            ORDER BY u.username
            """,
            (team["id"],),
        ).fetchall()
        result.append({
            "id": team["id"],
            "name": team["name"],
            "is_owner": team["owner_id"] == uid,
            "boards": [{"id": b["id"], "name": b["name"]} for b in boards],
            "members": [{"username": m["username"], "role": m["role"]} for m in members],
        })
    return jsonify(result)


# --- Teams ------------------------------------------------------------------

@app.route("/api/teams", methods=["POST"])
@login_required
def create_team():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        abort(400, description="Team name is required.")

    db = get_db()
    uid = current_user_id()
    cursor = db.execute("INSERT INTO teams (name, owner_id) VALUES (?, ?)", (name, uid))
    team_id = cursor.lastrowid
    db.execute(
        "INSERT INTO team_members (team_id, user_id, role) VALUES (?, ?, 'owner')",
        (team_id, uid),
    )
    # Every team starts with one board so it isn't empty.
    create_board(db, team_id, "Main Board", uid, DEFAULT_TEMPLATE)
    db.commit()
    return jsonify({"id": team_id, "name": name}), 201


@app.route("/api/teams/<int:team_id>/members", methods=["POST"])
@login_required
def add_team_member(team_id):
    db = get_db()
    require_team_member(db, team_id)

    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    if not username:
        abort(400, description="Username is required.")

    user = db.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
    if user is None:
        abort(404, description="No user with that username.")

    already = db.execute(
        "SELECT 1 FROM team_members WHERE team_id = ? AND user_id = ?", (team_id, user["id"])
    ).fetchone()
    if already:
        abort(409, description="That user is already on the team.")

    db.execute(
        "INSERT INTO team_members (team_id, user_id, role) VALUES (?, ?, 'member')",
        (team_id, user["id"]),
    )
    db.commit()
    return jsonify({"username": username, "role": "member"}), 201


# --- Boards -----------------------------------------------------------------

@app.route("/api/boards", methods=["POST"])
@login_required
def add_board():
    data = request.get_json(silent=True) or {}
    team_id = data.get("team_id")
    name = (data.get("name") or "").strip()
    template_key = data.get("template", DEFAULT_TEMPLATE)
    if template_key not in WORKFLOW_TEMPLATES:
        template_key = DEFAULT_TEMPLATE

    if not team_id or not name:
        abort(400, description="A team and board name are required.")

    db = get_db()
    require_team_member(db, team_id)
    board_id = create_board(db, team_id, name, current_user_id(), template_key)
    db.commit()
    return jsonify({"id": board_id, "name": name, "team_id": team_id}), 201


@app.route("/api/boards/<int:board_id>", methods=["GET"])
@login_required
def get_board(board_id):
    """Return a board's columns and the team members who can be assigned."""
    db = get_db()
    board = require_board_access(db, board_id)

    columns = db.execute(
        "SELECT key, label FROM board_columns WHERE board_id = ? ORDER BY position", (board_id,)
    ).fetchall()
    members = db.execute(
        """
        SELECT u.username FROM team_members tm
        JOIN users u ON u.id = tm.user_id
        WHERE tm.team_id = ? ORDER BY u.username
        """,
        (board["team_id"],),
    ).fetchall()
    return jsonify({
        "id": board["id"],
        "name": board["name"],
        "team_id": board["team_id"],
        "columns": [{"key": c["key"], "label": c["label"]} for c in columns],
        "members": [m["username"] for m in members],
    })


# --- Cards ------------------------------------------------------------------

@app.route("/api/boards/<int:board_id>/cards", methods=["GET"])
@login_required
def get_cards(board_id):
    db = get_db()
    require_board_access(db, board_id)
    rows = db.execute(
        "SELECT * FROM cards WHERE board_id = ? ORDER BY col, position", (board_id,)
    ).fetchall()
    return jsonify([row_to_card(r) for r in rows])


@app.route("/api/boards/<int:board_id>/cards", methods=["POST"])
@login_required
def create_card(board_id):
    db = get_db()
    require_board_access(db, board_id)

    data = request.get_json(silent=True) or {}
    title = (data.get("title") or "").strip()
    if not title:
        abort(400, description="Card title is required.")

    keys = board_column_keys(db, board_id)
    column = data.get("column")
    if column not in keys:
        column = keys[0] if keys else "todo"

    row = db.execute(
        "SELECT MAX(position) FROM cards WHERE board_id = ? AND col = ?", (board_id, column)
    ).fetchone()
    next_pos = (row[0] + 1) if row[0] is not None else 0

    cursor = db.execute(
        "INSERT INTO cards (title, description, col, position, labels, user_id, board_id) "
        "VALUES (?, '', ?, ?, '[]', ?, ?)",
        (title, column, next_pos, current_user_id(), board_id),
    )
    db.commit()
    new_row = db.execute("SELECT * FROM cards WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return jsonify(row_to_card(new_row)), 201


@app.route("/api/cards/<int:card_id>", methods=["PATCH"])
@login_required
def update_card(card_id):
    db = get_db()
    card = card_with_access(db, card_id)

    data = request.get_json(silent=True) or {}
    fields, values = [], []
    if "title" in data:
        title = (data["title"] or "").strip()
        if not title:
            abort(400, description="Card title cannot be empty.")
        fields.append("title = ?")
        values.append(title)
    if "description" in data:
        fields.append("description = ?")
        values.append(data["description"])
    if "column" in data:
        if data["column"] not in board_column_keys(db, card["board_id"]):
            abort(400, description="Unknown column for this board.")
        fields.append("col = ?")
        values.append(data["column"])
    if "labels" in data:
        fields.append("labels = ?")
        values.append(json.dumps(clean_labels(data["labels"])))

    if fields:
        values.append(card_id)
        db.execute(f"UPDATE cards SET {', '.join(fields)} WHERE id = ?", values)
        db.commit()

    updated = db.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
    return jsonify(row_to_card(updated))


@app.route("/api/cards/reorder", methods=["PATCH"])
@login_required
def reorder_cards():
    data = request.get_json(silent=True) or {}
    board_id = data.get("board_id")
    column = data.get("column")
    ids = data.get("ids")

    if not board_id or not isinstance(ids, list):
        abort(400, description="Need a board_id and a list of ids.")

    db = get_db()
    require_board_access(db, board_id)
    if column not in board_column_keys(db, board_id):
        abort(400, description="Unknown column for this board.")

    for position, card_id in enumerate(ids):
        # Scope the update to this board so a forged id can't move another
        # board's card.
        db.execute(
            "UPDATE cards SET col = ?, position = ? WHERE id = ? AND board_id = ?",
            (column, position, card_id, board_id),
        )
    db.commit()
    return "", 204


@app.route("/api/cards/<int:card_id>", methods=["DELETE"])
@login_required
def delete_card(card_id):
    db = get_db()
    card_with_access(db, card_id)  # aborts if no access
    db.execute("DELETE FROM comments WHERE card_id = ?", (card_id,))
    db.execute("DELETE FROM cards WHERE id = ?", (card_id,))
    db.commit()
    return "", 204


# --- Comments ---------------------------------------------------------------

@app.route("/api/cards/<int:card_id>/comments", methods=["GET"])
@login_required
def get_comments(card_id):
    db = get_db()
    card_with_access(db, card_id)
    rows = db.execute(
        """
        SELECT c.id, c.body, c.created_at, u.username
        FROM comments c JOIN users u ON u.id = c.user_id
        WHERE c.card_id = ? ORDER BY c.id
        """,
        (card_id,),
    ).fetchall()
    return jsonify([
        {"id": r["id"], "body": r["body"], "created_at": r["created_at"], "username": r["username"]}
        for r in rows
    ])


@app.route("/api/cards/<int:card_id>/comments", methods=["POST"])
@login_required
def add_comment(card_id):
    db = get_db()
    card_with_access(db, card_id)

    data = request.get_json(silent=True) or {}
    body = (data.get("body") or "").strip()
    if not body:
        abort(400, description="Comment cannot be empty.")

    cursor = db.execute(
        "INSERT INTO comments (card_id, user_id, body) VALUES (?, ?, ?)",
        (card_id, current_user_id(), body),
    )
    db.commit()
    row = db.execute(
        """
        SELECT c.id, c.body, c.created_at, u.username
        FROM comments c JOIN users u ON u.id = c.user_id
        WHERE c.id = ?
        """,
        (cursor.lastrowid,),
    ).fetchone()
    return jsonify(
        {"id": row["id"], "body": row["body"], "created_at": row["created_at"], "username": row["username"]}
    ), 201


# Create/migrate the database as soon as the app is imported. Production
# hosts import `app` via WSGI and never run the block below, so this must
# happen here rather than only under __main__.
init_db()


if __name__ == "__main__":
    # Local development server only. Production hosts (PythonAnywhere, etc.)
    # serve the `app` object through their own WSGI server and ignore this,
    # so debug mode here is never exposed publicly.
    app.run(debug=True, port=5001)
